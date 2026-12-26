"""PixelVerse Studio local server: JSON API + the interface in studio/ui. 127.0.0.1 only.

Protection against other web pages talking to it: Host and Origin checks plus a random per-run token that is only
handed to the app window. Clients can never send a command line: every action below builds its own command."""
import http.server
import json
import mimetypes
import os
import re
import secrets as pysecrets
import socketserver
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse

import pvcore as C
import review_server as R
from pvcore import PVError
from studio import connectors as K
from studio import handoff as H
from studio import providers as P
from studio import production
from studio import records
from studio import projects
from studio import sequences as Q
from studio import attempts as A
from studio import review as V
from studio.library import Library
from studio import secrets as S
from studio.jobs import Manager, script_cmd

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
SHOT_RE = re.compile(r"[A-Za-z0-9_\-]{2,24}")
VER_RE = re.compile(r"v\d{3}")
SETTINGS_ALLOWED = {("defaults", "film_transparent"), ("comfy", "url"), ("comfy", "ai_width"), ("comfy", "ai_height"), ("comfy", "steps"), ("comfy", "cfg"), ("comfy", "seed"),
                    ("comfy", "positive"), ("defaults", "frame_start"), ("defaults", "frame_end"), ("defaults", "fps"), ("defaults", "preview_w"),
                    ("defaults", "preview_h"), ("defaults", "final_w"), ("defaults", "final_h"), ("defaults", "final_samples"),
                    ("defaults", "exr_depth"), ("defaults", "blockout_engine"), ("defaults", "preview_exr_samples"), ("blender", "device"),
                    ("paths", "final_output"), ("apps", "ae_key_effect")}


class App:
    def __init__(self, workspace, lanes=None):
        C.load_config(os.path.join(workspace, "pixelverse.toml"))
        self.workspace = workspace
        self.library = Library(workspace)
        self.token = pysecrets.token_urlsafe(24)
        self.jobs = Manager(os.path.join(workspace, ".pv"), lanes)
        self.jobs.ended = A.job_ended
        for j in self.jobs.list():
            if j["status"] == "interrupted":             # the app was closed while these were waiting or running
                self.jobs._over(j)
        self._conn = (0, None)
        self.jobs.hooks["python_env.apply"] = K.apply_python_env
        self.lock = threading.Lock()

    # ---------------------------------------------------------- helpers
    def shot(self, s):
        if not SHOT_RE.fullmatch(s or ""):
            raise PVError("shot names use letters, digits, - and _ (2-24 characters)")
        return s

    def ver(self, shot, v):
        if v and not VER_RE.fullmatch(v):
            raise PVError("bad version")
        return v or C.latest(shot)

    def shots(self):
        root = C.rel(C.cfg()["paths"]["shots_root"])
        out = []
        for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if os.path.isdir(os.path.join(root, n, "scene")) and C.versions(n):
                v = C.latest(n)
                g = C.gate_status(n, v)
                st = C.load_state(n)
                out.append({"shot": n, "latest": v, "versions": C.versions(n), "scene": g["scene"].get("state"), "look": g["look"].get("state"),
                            "released": g["released"], "open_notes": g["open_notes"], "looks": len(g["look"].get("variants", [])),
                            "route": st["versions"].get(v, {}).get("route"), "description": C.cfg().get("shot", {}).get(n, {}).get("description", "")})
        return out

    def connectors(self, refresh=False):
        with self.lock:
            t, v = self._conn
            if refresh or v is None or time.time() - t > 20:
                v = K.detect_all()
                self._conn = (time.time(), v)
            return v

    # ---------------------------------------------------------- actions
    def action_shot_create(self, d):
        C.tools_python()          # raises with setup guidance when the tools environment is missing (installed app)
        shot = self.shot(d["shot"])
        if C.versions(shot):
            raise PVError(f"{shot} already exists")
        route = d.get("route", "B")
        if route == "A":
            if not os.path.isfile(d.get("blend", "")):
                raise PVError("choose an existing .blend file")
            args = ["init", shot, "--blend", d["blend"]]
        elif route == "import":
            if not os.path.isfile(d.get("src", "")):
                raise PVError("choose an exported .fbx / .abc / .usd file")
            args = ["import", shot, "--src", d["src"]] + (["--meters-per-unit", str(float(d["meters_per_unit"]))] if d.get("meters_per_unit") else [])
        else:
            args = ["init", shot]
        return {"job": self.jobs.submit_pv(f"Create {shot} ({route})", args, shot)}

    def action_run(self, d):
        if d.get("action") not in ("look", "compare", "crop"):
            C.tools_python()
        shot = self.shot(d["shot"])
        ver = self.ver(shot, d.get("version"))
        act = d["action"]
        extra = [str(x) for x in d.get("args", [])]
        title = {"inspect": "Inspect", "blockout": "Blockout movie", "exr": "EXR " + d.get("kind", "preview"), "verify": "Verify EXR " + d.get("kind", "sample"),
                 "guides": "AI guides", "look": "AI look", "final": "Final (plan)", "compare": "Compare versions", "crop": "Pixel crop"}.get(act)
        if not title:
            raise PVError("unknown action")
        args = [act, shot] + ([ver] if act != "compare" else []) 
        if act in ("exr", "verify", "guides"):
            args += ["--kind", d.get("kind", "sample" if act == "verify" else "preview")]
        if act == "compare":
            if not VER_RE.fullmatch(d.get("old", "")) or not VER_RE.fullmatch(d.get("new", "")):
                raise PVError("compare needs two versions")
            args = ["compare", shot, d["old"], d["new"]]
        if act == "crop":
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(d.get("look", ""))):
                raise PVError("crop needs a look id")
            args += ["--look", d["look"]]
            if d.get("box"):
                if not re.fullmatch(r"\d{1,5},\d{1,5},\d{1,5},\d{1,5}", str(d["box"])):
                    raise PVError("box must be x,y,w,h")
                args += ["--box", d["box"]]
        if act == "final" and d.get("confirm"):
            args += ["--confirm"] + self.attempt_args(d, shot, ver, "final")
        if act == "look":
            for k in ("provider", "prompt", "seed", "steps", "strength", "by"):
                if d.get(k) not in (None, ""):
                    args += ["--" + k, str(d[k])]
            args += self.consent_args(d) + self.reference_args(d)
            args += self.attempt_args(d, shot, ver, "look")
        return {"job": self.jobs.submit_pv(f"{title}  {shot} {ver}", args, shot, d.get("after"))}

    def attempt_args(self, d, shot, ver, kind, round_=None):
        """Every look and final render is written down before it is queued, so a stopped one leaves a trace too."""
        pid = d.get("provider") or "comfy_wan_vace"
        prov = P.load_providers().get(pid) if kind == "look" else None
        place = "render" if kind == "final" else "gpu" if not prov or P.describe(pid, prov)["local"] else "cloud" if prov["type"] == "cloud_http" else "remote"
        rec = A.plan(shot, kind, ver, place, provider=pid if kind == "look" else None, reason=d.get("reason"), why=d.get("why"), by=d.get("by"), round_=round_,
                     settings={k: d.get(k) for k in ("seed", "strength")} if kind == "look" else None)
        return ["--attempt", rec["id"]]

    def reference_args(self, d):
        """Checked before queueing, so a still that cannot be used is reported in the app at once."""
        pid = d.get("provider") or "comfy_wan_vace"
        provs = P.load_providers()
        if not d.get("ref") or pid not in provs:      # the job itself reports an unknown provider
            return []
        return ["--ref", P.check_reference(pid, provs[pid], d["ref"])]

    def consent_args(self, d):
        """Consent covers one address: the one shown to the person, or the current one if the caller did not say."""
        if not d.get("accept_cloud_upload"):
            return []
        pid = d.get("provider") or "comfy_wan_vace"
        prov = P.load_providers().get(pid)
        dest = P.describe(pid, prov)["destination"] if prov else None      # the job itself reports these faults
        if d.get("destination") and d["destination"] != dest:
            raise PVError(f"{pid} now sends to {dest}, not {d['destination']}. Nothing was queued; check the list and confirm again.")
        return ["--accept-cloud-upload"] + (["--cloud-destination", dest] if dest else [])

    def action_variants(self, d):
        """Several look variants at once: one job each. ComfyUI runs them one after another on the GPU,
        cloud providers run side by side (lane 'cloud')."""
        shot = self.shot(d["shot"])
        ver = self.ver(shot, d.get("version"))
        queue = []
        for i, v in enumerate(d.get("variants", [])[:12]):
            args = ["look", shot, ver]
            for k in ("provider", "prompt", "seed", "steps", "strength", "by"):
                x = v.get(k, d.get(k))
                if x not in (None, ""):
                    args += ["--" + k, str(x)]
            args += self.consent_args({**d, **v}) + self.reference_args({**d, **v})
            queue.append((f"Look variant {i + 1}  {shot} {ver}", args, {**d, **v}))
        if not queue:
            raise PVError("add at least one variant")
        if (d.get("reason") or "none") not in A.REASONS:
            raise PVError("choose a reason from the list")
        together = A.new_round()
        return {"jobs": [self.jobs.submit_pv(title, args + self.attempt_args(v, shot, ver, "look", together), shot) for title, args, v in queue]}

    def action_connector(self, d, confirm):
        a = d["action"]
        if a == "python_env.create":
            plan = K.plan_python_env()
        elif a == "ffmpeg.install":
            plan = K.plan_ffmpeg()
        elif a == "comfyui.models":
            root = d.get("models_root") or self.connectors()["comfyui"].get("models_root")
            if not root:
                raise PVError("tell me where ComfyUI's models folder is first")
            plan = K.plan_comfy_models(root, d.get("names"))
        elif a == "comfyui.install":
            target = d.get("target") or os.path.join(os.path.expanduser("~"), "ComfyUI_portable")
            plan = {"ok": True, "cmd": script_cmd(os.path.join(C.ROOT, "studio", "install_comfyui.py"), [target]), "size": "about 2 GB",
                    "note": "Downloads the portable NVIDIA build from github.com/comfyanonymous/ComfyUI releases. Experimental: not run on Windows by the author."}
        elif a == "comfyui.start":
            inst = self.connectors()["comfyui"]["installs"]
            if not inst:
                raise PVError("no ComfyUI install found")
            root = inst[0]
            bat = [os.path.join(os.path.dirname(root), n) for n in ("run_nvidia_gpu.bat", "run_cpu.bat") if os.path.exists(os.path.join(os.path.dirname(root), n))]
            pyemb = os.path.join(os.path.dirname(root), "python_embeded", "python.exe")
            cmd = [pyemb, "-s", os.path.join(root, "main.py"), "--windows-standalone-build"] if os.path.exists(pyemb) else [sys.executable, os.path.join(root, "main.py")]
            plan = {"ok": True, "cmd": cmd, "note": "Starts ComfyUI; leave the job running while you work.", "lane": "service"}
        elif a == "blender.link":
            if confirm:
                K.link_blender(d["path"])
            return {"done": True}
        elif a == "blender.use_bpy":
            if confirm:
                K.use_bpy_module()
            return {"done": True}
        elif a == "app.link":
            key = d["key"]
            if key not in ("maya_exe", "houdini_exe", "unreal_exe", "ae_exe", "nuke_exe", "corridorkey_dir"):
                raise PVError("unknown app")
            if confirm:
                K.link_app(key, d["path"])
            return {"done": True}
        elif a == "python_env.apply":
            if confirm:
                K.apply_python_env()
            return {"done": True}
        else:
            raise PVError("unknown connector action")
        if not confirm:
            return {"plan": {k: v for k, v in plan.items() if k != "env"}}
        if not plan.get("ok", True) and not plan.get("cmd"):
            raise PVError(plan.get("note", "cannot run"))
        jid = self.jobs.submit(a, None, plan.get("lane", "setup"), None, cmd=plan["cmd"])
        if a == "python_env.create":
            self.jobs.jobs[jid]["on_done"] = "python_env.apply"
        return {"job": jid}


def make_handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H_(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _auth(self, q):
            if self.headers.get("Host") not in hosts:
                return self._send(403, {"error": "bad host"}) or False
            o = self.headers.get("Origin")
            if o and o not in {f"http://{h}" for h in hosts}:
                return self._send(403, {"error": "bad origin"}) or False
            tok = self.headers.get("X-PV-Token") or (q.get("t") or [""])[0]
            if not pysecrets.compare_digest(tok, app.token):
                return self._send(401, {"error": "missing or wrong token; open the app from its own window"}) or False
            return True

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/index.html"):
                if self.headers.get("Host") not in hosts:
                    return self._send(403, {"error": "bad host"})
                return self._send(200, open(os.path.join(UI, "index.html"), encoding="utf-8").read(), "text/html; charset=utf-8")
            if u.path in ("/app.js", "/style.css"):
                return self._send(200, open(os.path.join(UI, u.path[1:]), encoding="utf-8").read(), "text/javascript; charset=utf-8" if u.path.endswith("js") else "text/css; charset=utf-8")
            if not self._auth(q):
                return
            try:
                self._get(u.path, q)
            except (PVError, KeyError, ValueError) as e:
                self._send(400, {"error": str(e) or "bad request"})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _get(self, path, q):
            if path == "/api/project/setup":
                return self._send(200, projects.settings(app.workspace))
            if path == "/api/plans":
                return self._send(200, production.plans(app.workspace, app.shot(q["shot"][0])))
            if path == "/api/briefs":
                return self._send(200, production.briefs(app.workspace))
            if path == "/api/library":
                return self._send(200, app.library.page(q.get("source", ["bridge"])[0],
                    q.get("search", [""])[0], int(q.get("offset", [0])[0])))
            if path == "/api/thumbnail":
                image = app.library.lookup(q["id"][0], "bridge")
                if image.stat().st_size > 8_000_000:
                    raise PVError("Preview too large")
                return self._send(200, image.read_bytes(), mimetypes.guess_type(image)[0],
                                  {"X-Content-Type-Options": "nosniff"})
            if path == "/api/production":
                return self._send(200, production.board(app.workspace, app.shots()))
            if path == "/api/sequences":
                return self._send(200, Q.overview())
            if path == "/api/attempts":
                return self._send(200, A.sequence_view(Q.read_sequence(q["sequence"][0])["id"]) if "sequence" in q else A.shot_view(app.shot(q["shot"][0])))
            if path == "/api/sequence":
                return self._send(200, Q.view(q["id"][0]))
            if path == "/api/review":
                return self._send(200, V.view(q["id"][0], q.get("a", [None])[0], q.get("b", [None])[0]))
            m = re.fullmatch(r"/sequence-review/([^/]+)/([^/]+)", path)
            if m and V.NAME.fullmatch(m.group(2)):
                return self._file(V.folder(Q.read_sequence(m.group(1))["id"]), m.group(2))
            m = re.fullmatch(r"/sequence-pixel/([^/]+)/(S\d{3,})/([a-z]+)/(\d{1,7})", path)
            if m:
                return self._send(200, *V.pixel(m.group(1), m.group(2), m.group(3), int(m.group(4)), q["v"][0]), {"X-Content-Type-Options": "nosniff"})
            m = re.fullmatch(r"/sequence-frame/([^/]+)/(E\d{3,})/(\d{1,7})", path)
            if m:
                return self._send(200, Q.frame_image(m.group(1), m.group(2), int(m.group(3))), "image/jpeg")
            m = re.fullmatch(r"/sequence-media/([^/]+)/(E\d{3,})", path)
            if m:
                return self._file(*Q.review_movie(m.group(1), m.group(2)))
            if path == "/api/overview":
                return self._send(200, {"workspace": app.workspace, "token_ok": True, "shots": app.shots(), "lanes": app.jobs.lanes,
                                        "jobs": {s: sum(1 for j in app.jobs.list() if j["status"] == s) for s in ("queued", "running", "failed")},
                                        "defaults": C.cfg()["defaults"], "secrets_backend": S.backend()})
            m = re.fullmatch(r"/api/shots/([^/]+)", path)
            if m:
                return self._send(200, R.status_json(app.shot(m.group(1))))
            if path == "/api/jobs":
                return self._send(200, [{k: v for k, v in j.items() if k not in ("env", "cmd")} for j in A.after_closing(app.jobs.list()[:200])])
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{8})/log", path)
            if m:
                return self._send(200, {"log": app.jobs.tail(m.group(1))})
            if path == "/api/connectors":
                return self._send(200, app.connectors(refresh=q.get("refresh") == ["1"]))
            if path == "/api/providers":
                return self._send(200, [dict(P.describe(k, v), **({} if k in P.BUILTIN else {"definition": v})) for k, v in P.load_providers().items()])
            m = re.fullmatch(r"/api/cloud-manifest/([^/]+)/([^/]+)/([^/]+)", path)
            if m:
                shot, ver, pid = app.shot(m.group(1)), app.ver(m.group(1), m.group(2)), m.group(3)
                p = P.load_providers()[pid]
                ref = P.check_reference(pid, p, (q.get("ref") or [""])[0])
                return self._send(200, P.cloud_upload_manifest({"gdir": os.path.join(C.ver_dir(shot, ver), "guides_preview"), "ref": ref}, p))
            m = re.fullmatch(r"/media/([^/]+)/(.+)", path)
            if m:
                return self._media(app.shot(m.group(1)), unquote(m.group(2)))
            self._send(404, {"error": "not found"})

        def _media(self, shot, rel):
            return self._file(C.shot_dir(shot), rel)

        def _file(self, root, rel):
            root = os.path.realpath(root)
            p = os.path.realpath(os.path.join(root, rel))
            if not p.startswith(root + os.sep) or not os.path.isfile(p):
                return self._send(404, {"error": "not found"})
            size = os.path.getsize(p)
            start, end, code = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
            n = end - start + 1
            self.send_response(code)
            self.send_header("Content-Type", mimetypes.guess_type(p)[0] or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(n))
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(p, "rb") as f:
                f.seek(start)
                left = n
                while left > 0:
                    b = f.read(min(1 << 20, left))
                    if not b:
                        break
                    try:
                        self.wfile.write(b)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(b)

        def do_POST(self):
            u = urlparse(self.path)
            if not self._auth(parse_qs(u.query)):
                return
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._send(415, {"error": "json only"})
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                self._post(u.path, d)
            except (PVError, KeyError, ValueError, TypeError) as e:
                self._send(400, {"error": str(e) or "bad request"})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _post(self, path, d):
            if path == "/api/project/setup":
                return self._send(200, projects.configure(app.workspace, d))
            if path == "/api/records":
                action = d.get("action")
                if action == "list":
                    return self._send(200, {"backups": records.snapshots(app.workspace)})
                if action == "backup":
                    return self._send(200, records.backup(app.workspace))
                if action == "recover":
                    return self._send(200, records.recover(app.workspace, d["id"]))
                if action == "excel":
                    return self._send(200, records.export(app.workspace, app.shots()))
                raise PVError("Unknown records action")
            if path == "/api/library/scan":
                app.library.scan(d["source"])
                return self._send(202, {"ok": True})
            if path == "/api/library/proxy":
                media = app.library.proxy(d["id"])
                return self._send(200, media.read_bytes(), "video/mp4")
            if path == "/api/production":
                production.save(app.workspace, d, app.shots())
                return self._send(200, {"ok": True})
            if path == "/api/sequences":
                r = Q.act(d)
                return self._send(200, {"job": app.jobs.submit_pv(*r["job"])} if r.get("job") else {"ok": True})
            if path == "/api/review/build":
                r = V.view(d["id"], d["a"], d["b"])
                return self._send(200, {"job": app.jobs.submit_pv(f"Before and after previews  {r['id']} {r['a']} {r['b']}", ["sequence-review", r["id"], r["a"], r["b"]])})
            if path == "/api/shot/create":
                return self._send(200, app.action_shot_create(d))
            if path == "/api/run":
                return self._send(200, app.action_run(d))
            if path == "/api/variants":
                return self._send(200, app.action_variants(d))
            if path == "/api/note":
                shot = app.shot(d["shot"])
                return self._send(200, {"id": C.add_note(shot, d["version"], d["frames"], d["text"], d.get("change", []), str(d.get("by", "director"))[:80])})
            if path == "/api/approve":
                shot = app.shot(d["shot"])
                return self._send(200, {"approval": C.approve(shot, d["version"], d["gate"], str(d.get("by", ""))[:80], bool(d.get("ignore_notes")), d.get("look_id"))})
            if path == "/api/revoke":
                return self._send(200, {"revoked": C.revoke(app.shot(d["shot"]), d["version"], d["gate"], str(d.get("by", ""))[:80])})
            if path == "/api/resolve":
                C.resolve_note(app.shot(d["shot"]), d["id"], d["in"])
                return self._send(200, {"ok": True})
            if path == "/api/revise":
                shot = app.shot(d["shot"])
                return self._send(200, {"job": app.jobs.submit_pv(f"Revise {shot}", ["revise", shot] + (["--from", d["from"]] if d.get("from") else []), shot)})
            if path == "/api/jobs/cancel":
                return self._send(200, {"ok": app.jobs.cancel(d["id"])})
            if path == "/api/connector/plan":
                return self._send(200, app.action_connector(d, False))
            if path == "/api/connector/run":
                r = app.action_connector(d, True)
                app.connectors(refresh=True) if r.get("done") else None
                return self._send(200, r)
            if path == "/api/settings":
                k = (d["section"], d["key"])
                if k not in SETTINGS_ALLOWED:
                    raise PVError("that setting cannot be changed from the app")
                K.set_toml(d["section"], d["key"], d["value"])
                return self._send(200, {"ok": True})
            if path == "/api/provider/save":
                P.save_provider(d["id"], d["definition"])
                if d.get("key"):
                    S.set_secret("provider:" + d["id"], d["key"])
                return self._send(200, {"ok": True})
            if path == "/api/provider/delete":
                P.delete_provider(d["id"])
                return self._send(200, {"ok": True})
            if path == "/api/provider/inspect-workflow":
                return self._send(200, {"nodes": P.comfy_inspect_workflow(d["workflow"])})
            if path == "/api/handoff":
                shot = app.shot(d["shot"])
                if d["target"] == "ag_prepare":
                    return self._send(200, H.alpha_gen_prepare(shot, d.get("plate"), d.get("name")))
                if d["target"] == "ag_join":
                    return self._send(200, H.alpha_gen_join(shot, d.get("name")))
                if d["target"] == "ck_prepare":
                    return self._send(200, H.corridorkey_prepare(shot, d.get("plate"), d.get("alpha_hint"), d.get("name")))
                if d["target"] == "ae_plate":
                    return self._send(200, H.plate_ae(shot, d.get("plate"), d.get("key_effect"), d.get("alpha_hint") or None, d.get("fps")))
                ver = app.ver(shot, d.get("version"))
                size = tuple(int(x) for x in d["size"].split("x")) if d.get("size") else None
                if d["target"] == "ae":
                    return self._send(200, H.after_effects(shot, ver, d.get("look_id"), size, key_effect=d.get("key_effect")))
                if d["target"] == "nuke":
                    bw = [(b["shot"], app.ver(b["shot"], b.get("version")), b.get("look_id")) for b in d.get("blend_with", [])]
                    return self._send(200, H.nuke(shot, ver, d.get("look_id"), size, blend_with=bw, overlap=int(d.get("overlap", 8)), fg=d.get("fg"), roto=d.get("roto")))
                raise PVError("target is ae, ae_plate or nuke")
            self._send(404, {"error": "not found"})

    return H_


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start(workspace, port=0, lanes=None):
    app = App(workspace, lanes)
    srv = Server(("127.0.0.1", port), None)
    srv.RequestHandlerClass = make_handler(app, srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return app, srv, f"http://127.0.0.1:{srv.server_address[1]}/?t={app.token}"
