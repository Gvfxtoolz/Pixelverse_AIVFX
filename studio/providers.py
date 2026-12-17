"""AI providers for the look step. Every provider takes the shot's guide videos and returns PNG frames;
pv.py does the rest (movie, hashes, review gate), so all providers go through the same approval flow.

  comfy_wan_vace  built in: Wan2.1 VACE 14B through a local ComfyUI
  comfy_custom    any local ComfyUI workflow (API format) plus a small input mapping
  cloud_http      any hosted video API that follows submit -> poll -> download (configured, no vendor code)

Provider definitions live in <workspace>/providers.json. API keys live in studio/secrets.py, never in that file.
"""
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid

import pvcore as C
from pvcore import PVError
from studio import secrets

BUILTIN = {"comfy_wan_vace": {"type": "comfy_wan_vace", "name": "Local ComfyUI - Wan2.1 VACE 14B (built in)", "local": True}}


def providers_path():
    return os.path.join(C.cfg()["_dir"], "providers.json")


def load_providers():
    out = {k: dict(v) for k, v in BUILTIN.items()}
    try:
        out.update(json.load(open(providers_path(), encoding="utf-8")).get("providers", {}))
    except (OSError, ValueError):
        pass
    return out


def save_provider(pid, definition):
    if not re.fullmatch(r"[a-z0-9_\-]{2,40}", pid) or pid in BUILTIN:
        raise PVError("provider id: 2-40 chars of a-z 0-9 _ -, and not a built-in name")
    if definition.get("type") not in ("comfy_custom", "cloud_http"):
        raise PVError("provider type must be comfy_custom or cloud_http")
    d = {}
    try:
        d = json.load(open(providers_path(), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    d.setdefault("providers", {})[pid] = definition
    json.dump(d, open(providers_path(), "w", encoding="utf-8"), indent=1)


def delete_provider(pid):
    try:
        d = json.load(open(providers_path(), encoding="utf-8"))
    except (OSError, ValueError):
        return
    d.get("providers", {}).pop(pid, None)
    json.dump(d, open(providers_path(), "w", encoding="utf-8"), indent=1)
    secrets.delete_secret("provider:" + pid)


def describe(pid, p):
    local = p.get("local", p["type"] != "cloud_http")
    return {"id": pid, "type": p["type"], "name": p.get("name", pid), "local": local,
            "uploads_leave_machine": not local, "has_key": secrets.has_secret("provider:" + pid) if p["type"] == "cloud_http" else None,
            "builtin": pid in BUILTIN}


# ---------------------------------------------------------------- shared
def frames_from_video(video, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    C.run([C.ffmpeg(), "-y", "-loglevel", "error", "-i", video, os.path.join(out_dir, "%04d.png")])
    return sorted(os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.endswith(".png"))


def _jpath(obj, path):
    for part in path.split("."):
        if isinstance(obj, list):
            obj = obj[int(part)]
        else:
            obj = obj[part]
    return obj


# ---------------------------------------------------------------- comfy
def _comfy(ctx):
    import sys
    sys.path.insert(0, os.path.join(C.ROOT, "tools"))
    from comfy_client import Comfy
    return Comfy(C.cfg()["comfy"]["url"])


def comfy_inspect_workflow(graph):
    """For the mapping screen: which nodes could be fed with a guide, a prompt, a seed ..."""
    kinds = {"LoadVideo": "video", "VHS_LoadVideo": "video", "LoadImage": "image", "CLIPTextEncode": "text",
             "KSampler": "sampler", "KSamplerAdvanced": "sampler", "RandomNoise": "seed", "SaveVideo": "output",
             "SaveImage": "output", "VHS_VideoCombine": "output", "EmptyImage": "size", "WanVaceToVideo": "vace"}
    res = []
    for nid, n in graph.items():
        if n.get("class_type") in kinds:
            ins = {k: v for k, v in n.get("inputs", {}).items() if not isinstance(v, list)}
            res.append({"node": nid, "class": n["class_type"], "role": kinds[n["class_type"]], "inputs": ins,
                        "title": (n.get("_meta") or {}).get("title", "")})
    return res


def run_comfy_custom(ctx, p):
    c = _comfy(ctx)
    if not c.alive():
        raise PVError("ComfyUI is not reachable at " + C.cfg()["comfy"]["url"])
    g = json.load(open(C.rel(p["workflow"]), encoding="utf-8")) if not isinstance(p.get("workflow"), dict) else json.loads(json.dumps(p["workflow"]))
    m = p.get("map", {})
    sub = f"pv/{ctx['shot']}_{ctx['ver']}"
    vals = {"guide_video": lambda: c.upload(os.path.join(ctx["gdir"], "guide_depth.mp4"), sub),
            "normal_video": lambda: c.upload(os.path.join(ctx["gdir"], "guide_normal.mp4"), sub),
            "mask_video": lambda: c.upload(os.path.join(ctx["gdir"], "guide_mask.mp4"), sub),
            "beauty_video": lambda: c.upload(os.path.join(ctx["gdir"], "guide_beauty.mp4"), sub),
            "reference_image": lambda: c.upload(ctx["ref"], sub) if ctx.get("ref") else None,
            "prompt": lambda: ctx["prompt"], "seed": lambda: ctx["seed"], "steps": lambda: ctx.get("steps"),
            "length": lambda: ctx["length"], "fps": lambda: ctx["fps"], "width": lambda: ctx["width"], "height": lambda: ctx["height"]}
    used = {}
    for key, target in m.items():
        if key not in vals:
            raise PVError(f"unknown mapping key {key!r}; allowed: {sorted(vals)}")
        v = vals[key]()
        if v is None:
            continue
        nid, inp = target["node"], target["input"]
        if nid not in g or inp not in g[nid].get("inputs", {}):
            raise PVError(f"mapping {key}: node {nid} has no input {inp!r} in this workflow")
        g[nid]["inputs"][inp] = v
        used[key] = v
    if not m.get("guide_video"):
        raise PVError("the mapping needs at least guide_video (which node receives the depth guide)")
    miss = c.missing_models(g)
    if miss:
        raise PVError("ComfyUI is missing: " + "; ".join(f"node {a} {b}.{c_}={d}" for a, b, c_, d in miss))
    json.dump(g, open(os.path.join(ctx["ldir"], "graph.api.json"), "w"), indent=1)
    pid = c.queue(g)
    entry = c.wait(pid, on_tick=lambda t: print(f"\r[pv] {t:5.0f}s", end="", flush=True))
    got = c.download(entry, os.path.join(ctx["ldir"], "comfy_out"))
    pngs = sorted(x for x in got if x.lower().endswith(".png"))
    if not pngs:
        vids = [x for x in got if x.lower().endswith((".mp4", ".webm", ".mov", ".mkv"))]
        if not vids:
            raise PVError("the workflow produced neither PNG frames nor a video")
        pngs = frames_from_video(vids[0], os.path.join(ctx["ldir"], "from_video"))
    return {"frames": pngs, "settings": {"workflow": os.path.basename(str(p.get("workflow"))), "mapped": sorted(used), "seed": ctx["seed"]}}


# ---------------------------------------------------------------- cloud (generic)
def _multipart(fields, files):
    b = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, path in files.items():
        ct = mimetypes.guess_type(path)[0] or "application/octet-stream"
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{os.path.basename(path)}"\r\nContent-Type: {ct}\r\n\r\n'.encode())
        out.append(open(path, "rb").read())
        out.append(b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


def cloud_upload_manifest(ctx, p):
    """Exactly what would leave the machine. Shown to the user before anything is sent."""
    files = {}
    for field, name in p.get("submit", {}).get("files", {}).items():
        path = os.path.join(ctx["gdir"], name)
        if os.path.exists(path):
            files[field] = {"file": name, "bytes": os.path.getsize(path)}
    return files


def run_cloud_http(ctx, p, pid):
    base = p["base_url"].rstrip("/")
    if not base.startswith("https://") and not base.startswith("http://127.0.0.1") and not base.startswith("http://localhost"):
        raise PVError("cloud providers must use https://")
    key = secrets.get_secret("provider:" + pid)
    headers = {}
    if p.get("auth"):
        if not key:
            raise PVError(f"no API key stored for provider {pid}; add it in Connectors -> AI")
        headers[p["auth"].get("header", "Authorization")] = (p["auth"].get("scheme", "Bearer") + " " + key).strip()
    sub = p["submit"]
    sub_vals = {"prompt": ctx["prompt"], "seed": ctx["seed"], "width": ctx["width"], "height": ctx["height"], "length": ctx["length"], "fps": ctx["fps"]}
    fields = {k: str(v).format(**sub_vals) for k, v in sub.get("fields", {}).items()}
    files = {f: os.path.join(ctx["gdir"], n) for f, n in sub.get("files", {}).items() if os.path.exists(os.path.join(ctx["gdir"], n))}
    if sub.get("body", "multipart") == "multipart":
        data, ctype = _multipart(fields, files)
    else:   # json_base64
        data = json.dumps({**fields, **{f: base64.b64encode(open(pth, "rb").read()).decode() for f, pth in files.items()}}).encode()
        ctype = "application/json"
    req = urllib.request.Request(base + sub["path"], data=data, method=sub.get("method", "POST"), headers={**headers, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise PVError(f"{pid}: submit failed, HTTP {e.code}: {e.read()[:300]!r}")
    jid = str(_jpath(resp, p["job_id_path"]))
    poll = p["poll"]
    t0 = time.time()
    while True:
        req = urllib.request.Request(base + poll["path"].format(id=jid), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            st = json.loads(r.read())
        s = str(_jpath(st, poll["status_path"]))
        print(f"\r[pv] {pid}: {s} ({time.time() - t0:.0f}s)", end="", flush=True)
        if s in poll.get("done", ["succeeded"]):
            break
        if s in poll.get("failed", ["failed"]):
            raise PVError(f"{pid}: the provider reported {s}")
        if time.time() - t0 > poll.get("timeout", 3600):
            raise PVError(f"{pid}: timed out after {poll.get('timeout', 3600)} s (job {jid} may still be running there)")
        time.sleep(poll.get("interval", 5))
    url = str(_jpath(st, p["result_path"]))
    out = os.path.join(ctx["ldir"], "cloud_result" + (os.path.splitext(url.split("?")[0])[1] or ".mp4"))
    req = urllib.request.Request(url if url.startswith("http") else base + url, headers=headers if url.startswith(base) or not url.startswith("http") else {})
    with urllib.request.urlopen(req, timeout=600) as r, open(out, "wb") as f:
        shutil.copyfileobj(r, f)
    return {"frames": frames_from_video(out, os.path.join(ctx["ldir"], "from_video")), "settings": {"provider_job": jid, "seed": ctx["seed"]}}


def run(pid, ctx):
    p = load_providers().get(pid)
    if not p:
        raise PVError(f"unknown provider {pid!r}; known: {sorted(load_providers())}")
    if p["type"] == "comfy_custom":
        return run_comfy_custom(ctx, p)
    if p["type"] == "cloud_http":
        return run_cloud_http(ctx, p, pid)
    raise PVError("provider " + pid + " is handled by the built-in path")
