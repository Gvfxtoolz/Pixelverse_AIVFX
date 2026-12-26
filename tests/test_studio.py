"""End-to-end test of the Studio backend against a temporary workspace.
Run with the tools Python:  python tests/test_studio.py [--keep]
Covers: shot creation (Route B), two blockouts running in parallel, notes/approval gates over HTTP, token + host protection,
cloud provider (a local mock server) incl. the upload consent gate, parallel look variants, per-variant approval, release,
hand-off scripts. Does NOT need ComfyUI, a GPU, After Effects or Nuke."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pvcore as C  # noqa: E402
from studio import server as SV  # noqa: E402

ok_n, bad = 0, []


def check(name, cond, detail=""):
    global ok_n
    if cond:
        ok_n += 1
        print("  PASS", name)
    else:
        bad.append(name)
        print("  FAIL", name, detail)


ws = tempfile.mkdtemp(prefix="pv_ws_")
os.environ["APPDATA"] = ws  # Keep the mock provider's file store in the test workspace.
shutil.copy(os.path.join(ROOT, "pixelverse.toml"), ws)
app, srv, url = SV.start(ws, lanes={"blender": 2, "cloud": 3})
base, token = url.split("?t=")
print("workspace", ws, base)


def call(path, body=None, tok=token, host=None):
    h = {"X-PV-Token": tok, "Content-Type": "application/json"}
    if host:
        h["Host"] = host
    req = urllib.request.Request(base + path.lstrip("/") if False else base.rstrip("/") + path, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {}


def wait_jobs(ids, timeout=600, overlap_check=None):
    overlapped = False
    t0 = time.time()
    while time.time() - t0 < timeout:
        js = {j["id"]: j for j in call("/api/jobs")[1]}
        if overlap_check:
            overlapped |= all(js[i]["status"] == "running" for i in ids)
        if all(js[i]["status"] in ("done", "failed", "cancelled") for i in ids):
            if overlap_check:
                check(overlap_check, overlapped, ids)
            return [js[i] for i in ids]
        time.sleep(0.1 if overlap_check and not overlapped else 1)
    raise SystemExit("timeout waiting for jobs")


print("-- protection")
if sys.platform == "win32":
    from studio import connectors
    connectors.link_existing_tool("python", sys.executable)
    connectors.link_existing_tool("ffmpeg", shutil.which("ffmpeg"))
    check("reuse Python without installing", os.path.samefile(C.tools_python(), sys.executable))
    check("linked FFmpeg and FFprobe", os.path.samefile(C.ffmpeg(), shutil.which("ffmpeg"))
          and os.path.samefile(C.ffprobe(), shutil.which("ffprobe")))
check("no token -> 401", call("/api/overview", tok="")[0] == 401)
check("wrong token -> 401", call("/api/overview", tok="x")[0] == 401)
check("bad Host -> 403", call("/api/overview", host="evil.example")[0] == 403)
check("valid token -> 200", call("/api/overview")[0] == 200)
check("client cannot set arbitrary settings", call("/api/settings", {"section": "tools", "key": "ffmpeg", "value": "calc.exe"})[0] == 400)

print("-- create two shots, blockouts in parallel (lane blender=2)")
j1 = call("/api/shot/create", {"shot": "T1", "route": "B"})[1]["job"]
j2 = call("/api/shot/create", {"shot": "T2", "route": "B"})[1]["job"]
r = wait_jobs([j1, j2])
check("both shots created", all(j["status"] == "done" for j in r), [j["status"] for j in r])
check("shot name validated", call("/api/shot/create", {"shot": "../x", "route": "B"})[0] == 400)
hub = "/api/production"
check("production requires token", call(hub, tok="")[0] == 401)
check("catalog requires token", call("/api/library", tok="")[0] == 401)
check("empty workspace has no catalog", call("/api/library")[1]["total"] == 0)
check("arbitrary scan path refused", call("/api/library/scan", {"source": ws})[0] == 400)
check("local brief saved", call(hub, {"action":"brief", "body":"Protect signs", "route":"Hybrid", "budget":"Offline"})[0] == 200
      and call("/api/briefs")[1][0]["body"] == "Protect signs")
setup_url = "/api/project/setup"
check("setup requires token", call(setup_url, tok="")[0] == 401)
setup = call(setup_url)[1]
params = dict(action="preview", name="Example", code="EX", groups=["review"],
              revision=setup["revision"], prior=setup["project"])
check("setup refuses paths", call(setup_url, dict(params, groups=["../escape"]))[0] == 400)
preview = call(setup_url, params)[1]
check("preview leaves project folders untouched", not os.path.exists(os.path.join(ws, "06_Review")))
check("setup needs matching preview", call(setup_url, dict(params, action="apply", signature="stale"))[0] == 400)
check("project saved", call(setup_url, dict(params, action="apply", signature=preview["signature"]))[0] == 200)
check("selected folder group created", os.path.isdir(os.path.join(ws, "06_Review", "Client"))
      and not os.path.exists(os.path.join(ws, "07_Deliveries")))
plan = dict(action="plan", brief_id=call("/api/briefs")[1][0]["id"], shot="T1",
            version="v001", artist="Tester", protected="Window sign",
            tasks=[{"label":"Check text", "done":False}])
check("plan requires protected elements", call(hub, dict(plan, protected=""))[0] == 400)
check("invalid task flag rejected", call(hub, dict(plan, tasks=[{"label":"Review", "done":"yes"}]))[0] == 400)
check("plan linked to shot revision", call(hub, plan)[0] == 200)
check("stale plan cannot overwrite", call(hub, plan)[0] == 400)
plans_url = "/api/plans?shot=T1"
first = call(plans_url)[1][0]
check("plan completion recorded", call(hub, dict(plan, previous=first["id"], tasks=[{"label":"Check text","done":True}]))[0] == 200)
history = call(plans_url)[1]
check("original plan preserved", len(history) == 2 and history[0]["tasks"][0]["done"]
      and not history[1]["tasks"][0]["done"] and history[0]["body"] == "Protect signs")
check("plans isolated by shot", call("/api/plans?shot=T2")[1] == [])
records = "/api/records"
check("backup requires token", call(records, {"action":"backup"}, tok="")[0] == 401)
saved = call(records, {"action":"backup"})[1]
check("snapshot listed", saved["id"] in call(records, {"action":"list"})[1]["backups"])
check("reject arbitrary restore source", call(records, {"action":"recover", "id":"../production"})[0] == 400)
copy = call(records, {"action":"recover", "id":saved["id"]})[1]
check("restore in isolated folder", copy["counts"] == saved["counts"] and os.path.isfile(copy["path"])
      and copy["path"] != saved["path"])
entry = {"action": "log", "shot": "T1", "version": "v001", "sequence": "SQ01",
         "artist": "Artist", "task": "Layout", "due": "2027-03-01", "note": "First pass"}
check("reject stale revision", call(hub, dict(entry, version="v009"))[0] == 400)
check("reject bad date", call(hub, dict(entry, due="2027-02-30"))[0] == 400)
check("assign shot", call(hub, entry)[0] == 200)
check("record next artist", call(hub, dict(entry, artist="Second"))[0] == 200)
board = call(hub)[1]
check("persistent assignment and history", board["project"]["code"] == "EX"
      and board["shots"][0]["assignment"]["artist"] == "Second"
      and board["shots"][1]["assignment"] is None
      and [x["artist"] for x in board["history"]] == ["Second", "Artist"])
b1 = call("/api/run", {"shot": "T1", "action": "blockout"})[1]["job"]
b2 = call("/api/run", {"shot": "T2", "action": "blockout"})[1]["job"]
r = wait_jobs([b1, b2], overlap_check="two blockouts run at the same time")
check("both blockouts finished", all(j["status"] == "done" for j in r), [j["status"] for j in r])
st1 = call("/api/shots/T1")[1]["versions"][0]["gates"]
check("gate 1 awaiting review after blockout", st1["scene"]["state"] == "awaiting_review", st1["scene"])
check("look gate blocked before approval", st1["look"]["state"] == "blocked")
check("preview EXR refused before approval", call("/api/run", {"shot": "T1", "action": "exr", "kind": "preview"})[0] == 200 and wait_jobs([call("/api/run", {"shot": "T1", "action": "exr", "kind": "preview"})[1]["job"]])[0]["status"] == "failed")

print("-- notes and approval")
check("note outside range rejected", call("/api/note", {"shot": "T1", "version": "v001", "frames": "40-99", "text": "x"})[0] == 400)
nid = call("/api/note", {"shot": "T1", "version": "v001", "frames": "24-48", "text": "reduce fog", "change": ["lights"], "by": "Dir"})[1]["id"]
check("open note blocks approval", call("/api/approve", {"shot": "T1", "version": "v001", "gate": "scene", "by": "Dir"})[0] == 400)
call("/api/resolve", {"shot": "T1", "id": nid, "in": "v001"})
check("approve scene", call("/api/approve", {"shot": "T1", "version": "v001", "gate": "scene", "by": "Dir"})[0] == 200)
check("scene gate approved", call("/api/shots/T1")[1]["versions"][0]["gates"]["scene"]["state"] == "approved")

print("-- cloud provider against a local mock service")
vdir = os.path.join(ws, "mock"); os.makedirs(vdir)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=848x480:rate=24", "-frames:v", "5", "-pix_fmt", "yuv420p", os.path.join(vdir, "out.mp4")], check=True)
seen = {"auth": None, "files": [], "n": 0, "t0": {}}


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        seen["auth"] = self.headers.get("Authorization")
        body = self.rfile.read(int(self.headers["Content-Length"]))
        seen["files"] = [x.decode(errors="ignore") for x in __import__("re").findall(rb'filename="([^"]+)"', body)]
        seen["n"] += 1
        jid = f"job{seen['n']}"
        seen["t0"][jid] = time.time()
        self._j({"id": jid})
    def do_GET(self):
        if self.path.startswith("/v1/jobs/"):
            age = time.time() - seen["t0"].get(self.path.rsplit("/", 1)[-1], 0)
            self._j({"status": "running"} if age < 5 else {"status": "succeeded", "output": {"url": "/files/out.mp4"}})
        elif self.server is ms:          # the result lives on another server, as with a file host
            self.send_response(302); self.send_header("Location", files_url + self.path); self.send_header("Content-Length", "0"); self.end_headers()
        else:
            seen.setdefault("file_host_auth", []).append(self.headers.get("Authorization"))
            b = open(os.path.join(vdir, "out.mp4"), "rb").read()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def _j(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


ms = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
fs = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
for s_ in (ms, fs):
    threading.Thread(target=s_.serve_forever, daemon=True).start()
files_url = f"http://127.0.0.1:{fs.server_address[1]}"
mock = f"http://127.0.0.1:{ms.server_address[1]}"
prov = {"type": "cloud_http", "name": "Mock cloud", "base_url": mock, "auth": {"header": "Authorization", "scheme": "Bearer"},
        "submit": {"method": "POST", "path": "/v1/jobs", "body": "multipart", "files": {"video": "guide_depth.mp4", "mask": "guide_mask.mp4"}, "fields": {"prompt": "{prompt}", "seed": "{seed}"}},
        "job_id_path": "id", "poll": {"path": "/v1/jobs/{id}", "interval": 0.3, "status_path": "status", "done": ["succeeded"], "failed": ["failed"]}, "result_path": "output.url"}
check("save provider + key", call("/api/provider/save", {"id": "mockcloud", "definition": prov, "key": "sk-test-123"})[0] == 200)
pl = {p["id"]: p for p in call("/api/providers")[1]}
check("provider listed as cloud, key present, key not echoed", pl["mockcloud"]["uploads_leave_machine"] and pl["mockcloud"]["has_key"] and "sk-test" not in json.dumps(pl))
gdst = os.path.join(ws, "shots", "T1", "v001", "guides_preview")
# The mock checks upload selection, not guide content. Use the synthetic clip above.
os.makedirs(gdst)
with open(os.path.join(gdst, "guides.json"), "w", encoding="utf-8") as f:
    json.dump({"frames_in": 5}, f)
for name in ("guide_depth.mp4", "guide_mask.mp4", "guide_beauty.mp4"):
    shutil.copyfile(os.path.join(vdir, "out.mp4"), os.path.join(gdst, name))
man = call("/api/cloud-manifest/T1/v001/mockcloud")[1]
check("upload manifest lists the files that would leave the machine", set(man) == {"video", "mask"}, man)
refused = wait_jobs([call("/api/run", {"shot": "T1", "action": "look", "provider": "mockcloud"})[1]["job"]])[0]
check("cloud look refused without consent", refused["status"] == "failed" and "leave this computer" in app.jobs.tail(refused["id"]))
print("-- ComfyUI on another computer (reserved address; refused before any connection)")
still = os.path.join(ws, "hero.png")
open(still, "wb").write(b"still")
far = "http://192.0.2.10:8188"
check("ComfyUI address saved", call("/api/settings", {"section": "comfy", "key": "url", "value": far})[0] == 200)
wan = [p for p in call("/api/providers")[1] if p["id"] == "comfy_wan_vace"][0]
check("remote ComfyUI is listed as leaving this computer", wan["uploads_leave_machine"] and wan.get("destination") == far, wan)
man = call("/api/cloud-manifest/T1/v001/comfy_wan_vace?ref=" + urllib.request.quote(still))[1]
check("its file list includes the reference still", [f["file"] for f in man.values()] == ["guide_depth.mp4", "guide_mask.mp4", "hero.png"], man)
refused = wait_jobs([call("/api/run", {"shot": "T1", "action": "look"})[1]["job"]])[0]
log = app.jobs.tail(refused["id"])
check("remote ComfyUI look refused without consent", refused["status"] == "failed" and "leave this computer" in log and far in log, log[-300:])
c, r = call("/api/variants", {"shot": "T1", "variants": [{"seed": 1}], "accept_cloud_upload": True, "by": "Dir", "destination": "http://127.0.0.1:8188"})
check("consent for another address queues nothing", c == 400 and "confirm again" in r.get("error", ""), r)
check("ComfyUI address restored", call("/api/settings", {"section": "comfy", "key": "url", "value": "http://127.0.0.1:8188"})[0] == 200)
check("local ComfyUI stays local", [p for p in call("/api/providers")[1] if p["id"] == "comfy_wan_vace"][0]["local"])
v = call("/api/variants", {"shot": "T1", "variants": [{"seed": 1, "provider": "mockcloud"}, {"seed": 2, "provider": "mockcloud"}, {"seed": 3, "provider": "mockcloud"}],
                           "accept_cloud_upload": True, "by": "Dir"})[1]["jobs"]
res = wait_jobs(v, overlap_check="three cloud variants run side by side")
spent = call("/api/attempts?shot=T1")[1]
check("each look is recorded once, with its time and look", sorted((r["status"], r["place"]) for r in spent["rows"] if r["result"]) == [("done", "cloud")] * 3
      and all(r["minutes"] is not None for r in spent["rows"] if r["result"]) and len({r["result"] for r in spent["rows"] if r["result"]}) == 3, spent["rows"])
check("variants finished", all(j["status"] == "done" for j in res), [(j["status"], app.jobs.tail(j["id"])[-300:]) for j in res if j["status"] != "done"])
check("API key was sent as a bearer token", seen["auth"] == "Bearer sk-test-123")
check("API key did not follow the result to another server", seen.get("file_host_auth") == [None] * 3, seen.get("file_host_auth"))
check("only guide videos were uploaded", set(seen["files"]) <= {"guide_depth.mp4", "guide_mask.mp4"} and seen["files"], seen["files"])
g = call("/api/shots/T1")[1]["versions"][0]["gates"]["look"]
ids = [x["id"] for x in g["variants"]]
check("three distinct look ids reserved in parallel", len(set(ids)) == 3, ids)
check("consent recorded in the event log", any("cloud upload accepted" in e["msg"] for e in call("/api/shots/T1")[1]["events"]))
check("approve variant 2", call("/api/approve", {"shot": "T1", "version": "v001", "gate": "look", "by": "Dir", "look_id": ids[1]})[0] == 200)
g = call("/api/shots/T1")[1]["versions"][0]["gates"]
check("look gate approved for the chosen variant", g["look"]["state"] == "approved" and g["look"]["id"] == ids[1], g["look"].get("id"))
check("shot released for final", g["released"])
print("-- pixel crop")
cj = wait_jobs([call("/api/run", {"shot": "T1", "version": "v001", "action": "crop", "look": ids[0], "box": "10,10,120,80"})[1]["job"]])[0]
check("crop job done", cj["status"] == "done", app.jobs.tail(cj["id"])[-300:])
gv = call("/api/shots/T1")[1]["versions"][0]["gates"]["look"]["variants"]
cv = [x for x in gv if x["id"] == ids[0]][0]
cp = os.path.join(ws, "shots", "T1", cv["crop"] or "missing")
check("crop movie exists and is listed on the variant", cv["crop"] and os.path.exists(cp), cv["crop"])
if cv["crop"] and os.path.exists(cp):
    ci = C.probe_movie(cp)
    check("crop is two 2x panels side by side (480x160)", tuple(ci["size"]) == (480, 160), ci["size"])
check("crop does not change approval", call("/api/shots/T1")[1]["versions"][0]["gates"]["released"])
check("bad crop box rejected", call("/api/run", {"shot": "T1", "version": "v001", "action": "crop", "look": ids[0], "box": "1;rm"})[0] == 400)
bj = wait_jobs([call("/api/run", {"shot": "T1", "version": "v001", "action": "crop", "look": ids[0], "box": "5000,0,100,100"})[1]["job"]])[0]
check("out-of-range box fails cleanly", bj["status"] == "failed" and "must lie inside" in app.jobs.tail(bj["id"]))
os.remove(os.path.join(ws, "shots", "T1", g["look"]["preview"]["movie"]))
g2 = call("/api/shots/T1")[1]["versions"][0]["gates"]
check("deleting the approved preview reopens the look gate", g2["look"]["state"] != "approved" and not g2["released"], g2["look"]["state"])

print("-- hand-off scripts")
sx = os.path.join(ws, "shots", "T2", "v001", "exr_preview"); os.makedirs(sx)
for i in (1, 2, 24, 25, 48):
    srcf = os.path.join(ROOT, "shots", "SH010", "v001", "exr_sample", f"SH010_v001_{i:04d}.exr")
    if os.path.exists(srcf):
        os.symlink(srcf, os.path.join(sx, f"T2_v001_{i:04d}.exr"))
    else:
        open(os.path.join(sx, f"T2_v001_{i:04d}.exr"), "wb").close()   # hand-off only needs the file names
ae = call("/api/handoff", {"shot": "T2", "target": "ae", "size": "3840x2160", "key_effect": "ADBE Keylight 906"})
check("After Effects script written", ae[0] == 200 and os.path.exists(ae[1]["script"]) and "ADBE Keylight 906" in open(ae[1]["script"]).read(), ae)
nk = call("/api/handoff", {"shot": "T2", "target": "nuke", "size": "3840x2160", "blend_with": [{"shot": "T2", "version": "v001"}], "overlap": 8})
check("Nuke script written", nk[0] == 200 and os.path.exists(nk[1]["script"]), nk)
if nk[0] == 200:
    src = open(nk[1]["script"]).read()
    compile(src, "nuke_build.py", "exec")
    check("Nuke script is valid Python and contains the dissolve", "Dissolve" in src and "Merge2" in src)

print("-- live-action plate (green screen) hand-off")
pd = os.path.join(ws, "plate_in"); os.makedirs(pd)
for i in range(1001, 1049):
    open(os.path.join(pd, f"gs_plate.{i:04d}.exr"), "wb").close()
ap = call("/api/handoff", {"shot": "T2", "target": "ae_plate", "plate": os.path.join(pd, "gs_plate.1010.exr"), "key_effect": "ADBE Test Key"})
check("plate script written, sequence 1001-1048 detected",
      ap[0] == 200 and ap[1]["plate"]["first"] == 1001 and ap[1]["plate"]["last"] == 1048 and ap[1]["plate"]["count"] == 48, ap)
if ap[0] == 200:
    jsx = open(ap[1]["script"]).read()
    check("plate script has key effect, escaped path, render queue", "ADBE Test Key" in jsx and "gs_plate.1001.exr" in jsx and "renderQueue" in jsx)
check("missing plate gives a clear error", call("/api/handoff", {"shot": "T2", "target": "ae_plate", "plate": os.path.join(ws, "nope")})[0] == 400)
kd = os.path.join(ws, "keyed"); os.makedirs(kd)
for i in range(0, 48):
    open(os.path.join(kd, f"T2_fg_{i:05d}.exr"), "wb").close()
nk2 = call("/api/handoff", {"shot": "T2", "target": "nuke", "size": "3840x2160", "fg": {"path": kd, "premultiplied": False, "colorspace": "sRGB"}})
check("Nuke script with keyed foreground", nk2[0] == 200, nk2)
if nk2[0] == 200:
    src2 = open(nk2[1]["script"]).read()
    compile(src2, "nuke_fg.py", "exec")
    check("FG merged over the render, premult for straight, padding from disk, no warnings",
          "FG_over_BG" in src2 and "Premult_FG" in src2 and "T2_fg_%05d.exr" in src2 and not nk2[1]["warnings"], nk2[1])
nk3 = call("/api/handoff", {"shot": "T2", "target": "nuke", "fg": {"path": os.path.join(kd, "T2_fg_00000.exr")}})
check("same result when one frame is given", nk3[0] == 200 and "T2_fg_%05d.exr" in open(nk3[1]["script"]).read())

print("-- CorridorKey (free CLI) preparation")
hd = os.path.join(ws, "hint_in"); os.makedirs(hd)
for i in range(1001, 1049):
    open(os.path.join(hd, f"hint.{i:04d}.png"), "wb").close()
ck0 = call("/api/handoff", {"shot": "T2", "target": "ck_prepare", "plate": pd})
check("CorridorKey prep refuses a missing alpha hint", ck0[0] == 400 and "alpha hint" in json.dumps(ck0[1]), ck0)
ck = call("/api/handoff", {"shot": "T2", "target": "ck_prepare", "plate": pd, "alpha_hint": hd})
check("CorridorKey folder prepared", ck[0] == 200 and len(os.listdir(os.path.join(ck[1]["dir"], "Input"))) == 48 and len(os.listdir(os.path.join(ck[1]["dir"], "AlphaHint"))) == 48, ck)
if ck[0] == 200:
    bt = open(ck[1]["script"]).read()
    check(".bat has the documented commands and no invented flags", "corridorkey_cli.py wizard --win_path" in bt and "run_inference --backend torch" in bt and b"\r\n" in open(ck[1]["script"], "rb").read())
cn = [a for a in call("/api/connectors")[1]["apps"] if a["id"] == "corridorkey"]
check("CorridorKey connector listed, not found by default, licence note present", cn and not cn[0]["found"] and "licence" in cn[0], cn)
check("CorridorKey path may be linked", call("/api/connector/run", {"action": "app.link", "key": "corridorkey_dir", "path": ws, "confirm": False})[0] == 200)

print("-- solved camera import (live-action)")
import subprocess, tempfile
td = tempfile.mkdtemp(prefix="pv_cam_")
mk = os.path.join(td, "mk.py"); fbx = os.path.join(td, "solved.fbx")
open(mk, "w").write("import bpy\nbpy.ops.wm.read_factory_settings(use_empty=True)\nsc=bpy.context.scene\nsc.frame_start,sc.frame_end=1,48\n"
    "bpy.ops.mesh.primitive_cube_add()\ncd=bpy.data.cameras.new('SolvedCam'); cd.lens=28\nc=bpy.data.objects.new('SolvedCam',cd); sc.collection.objects.link(c); sc.camera=c\n"
    "for f in range(1,49):\n    c.location=(f*0.05,-8,1.5); c.keyframe_insert('location',frame=f)\n"
    f"bpy.ops.export_scene.fbx(filepath={fbx!r})\n")
subprocess.run([sys.executable, mk], capture_output=True)
cfgj = os.path.join(td, "cfg.json"); json.dump({"shot": "LT1", "version": "v001", "frame_start": 1, "frame_end": 48, "fps": 24, "preview_w": 960, "preview_h": 540}, open(cfgj, "w"))
outb = os.path.join(td, "o.blend")
r = subprocess.run([sys.executable, os.path.join(ROOT, "blender", "import_dcc.py"), "--cfg", cfgj, "--src", fbx, "--out", outb, "--plate-size", "2048x858"], capture_output=True, text=True)
rep = json.load(open(outb + ".import_report.json")) if os.path.exists(outb + ".import_report.json") else {}
check("solved camera imported with lens and 48 keys", rep.get("camera", {}).get("lens_mm") == 28.0 and rep["camera"]["keyframes"] == 48, r.stderr[-300:])
check("plate/shot aspect mismatch is reported", any("aspect" in w for w in rep.get("warnings", [])))

print("-- LTX Alpha Gen: prepare, join, Nuke roto comp")
ag_in = os.path.join(ws, "ag_plate.mp4")
subprocess.run([C.ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=24", "-frames:v", "125", "-pix_fmt", "yuv420p", ag_in], check=True)
agp = call("/api/handoff", {"shot": "T2", "target": "ag_prepare", "plate": ag_in, "name": "agt"})
check("plate cut into 121 + 4 (padded to 9) frames, 1920x1088", agp[0] == 200 and [sg["used"] for sg in agp[1]["segments"]] == [121, 4]
      and [sg["frames_in_clip"] for sg in agp[1]["segments"]] == [121, 9] and agp[1]["padded_size"] == [1920, 1088], agp)
if agp[0] == 200:
    i1 = C.probe_movie(os.path.join(agp[1]["in_dir"], "seg_001.mp4")); i2 = C.probe_movie(os.path.join(agp[1]["in_dir"], "seg_002.mp4"))
    check("clips have 8n+1 frames and legal size", i1["frames"] == 121 and i2["frames"] == 9 and i1["size"] == [1920, 1088], (i1, i2))
    check("clip-join and padding warnings given", any("join" in w for w in agp[1]["warnings"]) and any("padded" in w for w in agp[1]["warnings"]), agp[1]["warnings"])
    check("join refuses when results are missing", call("/api/handoff", {"shot": "T2", "target": "ag_join", "name": "agt"})[0] == 400)
    for sg in agp[1]["segments"]:      # stand-in for the model: top half white, bottom half black, same length as the clip
        n = sg["frames_in_clip"]
        subprocess.run([C.ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=1920x544:r=24", "-f", "lavfi", "-i", "color=c=black:s=1920x544:r=24",
                        "-filter_complex", "[0:v][1:v]vstack", "-frames:v", str(n), "-pix_fmt", "yuv420p", os.path.join(agp[1]["out_dir"], f"seg_{sg['id']:03d}.mp4")], check=True)
    agj = call("/api/handoff", {"shot": "T2", "target": "ag_join", "name": "agt"})
    check("matte rebuilt: 125 frames at 1920x1080", agj[0] == 200 and agj[1]["frames"] == 125 and agj[1]["size"] == [1920, 1080], agj)
    if agj[0] == 200:
        from PIL import Image
        im = Image.open(os.path.join(agj[1]["matte_dir"], "matte.0001.png")).convert("L")
        check("matte values: top white, bottom black, plate size", im.size == (1920, 1080) and im.getpixel((100, 100)) >= 250 and im.getpixel((100, 1000)) <= 5, (im.size, im.getpixel((100, 100)), im.getpixel((100, 1000))))
        im2 = Image.open(os.path.join(agj[1]["matte_dir"], "matte.0125.png"))
        check("last frame present (numbering follows the plate)", im2.size == (1920, 1080))
        nr = call("/api/handoff", {"shot": "T2", "target": "nuke", "size": "3840x2160", "roto": {"plate": ag_in, "matte": agj[1]["matte_dir"], "colorspace": "sRGB", "erode": 1, "blur": 2}})
        check("Nuke roto script built", nr[0] == 200, nr)
        if nr[0] == 200:
            sr = open(nr[1]["script"]).read(); compile(sr, "nuke_roto.py", "exec")
            check("plate < CG < element order, matte is raw data, opaque-CG warning",
                  "CG_over_plate" in sr and "Element_over_CG" in sr and "['raw']" in sr and "Matte_erode" in sr and any("opaque" in w for w in nr[1]["warnings"]), nr[1]["warnings"])
check("film_transparent can be switched on from the app", call("/api/settings", {"section": "defaults", "key": "film_transparent", "value": True})[0] == 200)

print()
print(f"{ok_n} passed, {len(bad)} failed" + (": " + ", ".join(bad) if bad else ""))
app.jobs.stop()
if "--keep" not in sys.argv:
    shutil.rmtree(ws, ignore_errors=True)
sys.exit(1 if bad else 0)
