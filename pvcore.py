"""PixelVerse core: config, shot/version layout, review state and approval gates.

Standard library only, so it runs with any Python >= 3.11 (needs tomllib).
Heavy work (Blender, EXR maths, ComfyUI) is done by the scripts in blender/ and tools/,
started as subprocesses with the interpreter named in pixelverse.toml.
"""
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib

ROOT = os.path.dirname(os.path.abspath(__file__))
_lock = threading.RLock()


class PVError(Exception):
    pass


# ------------------------------------------------------------------ config
_cfg = {}


def load_config(path=None):
    path = path or os.environ.get("PV_CONFIG") or os.path.join(ROOT, "pixelverse.toml")
    with open(path, "rb") as f:
        c = tomllib.load(f)
    c["_file"] = os.path.abspath(path)
    c["_dir"] = os.path.dirname(c["_file"])
    _cfg.clear()
    _cfg.update(c)
    return _cfg


def cfg():
    if not _cfg:
        load_config()
    return _cfg


def rel(p):
    """Path from the config; relative paths are relative to the config file."""
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(cfg()["_dir"], p))


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def sha256_file(path, chunk=1 << 22):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


_seen = {}


def quick_sha(path):
    """The hash for status pages, which refresh every few seconds: read again only when size or time changed.
    Approvals and final renders never use it. They hash the file in full."""
    s = os.stat(path)
    key = (s.st_size, s.st_mtime_ns)
    old = _seen.get(path)
    if old and old[0] == key:
        return old[1]
    sha = sha256_file(path)
    if time.time() - s.st_mtime > 2:       # a file written a moment ago may change again within the same time stamp
        _seen[path] = (key, sha)
    return sha


# ------------------------------------------------------------------ layout
def shot_dir(shot):
    return os.path.join(rel(cfg()["paths"]["shots_root"]), shot)


def blend_path(shot, ver):
    return os.path.join(shot_dir(shot), "scene", f"{shot}_{ver}.blend")


def ver_dir(shot, ver):
    return os.path.join(shot_dir(shot), ver)


def final_dir(shot, ver):
    return os.path.join(rel(cfg()["paths"]["final_output"]), shot, ver, "final")


def versions(shot):
    out = []
    for p in glob.glob(os.path.join(shot_dir(shot), "scene", f"{shot}_v*.blend")):
        m = re.fullmatch(rf"{re.escape(shot)}_(v\d+)\.blend", os.path.basename(p))
        if m:
            out.append(m.group(1))
    return sorted(out)


def latest(shot):
    v = versions(shot)
    if not v:
        raise PVError(f"no scene versions for {shot}; run: pv.py init {shot}")
    return v[-1]


def next_version(shot):
    v = versions(shot)
    return "v%03d" % (int(v[-1][1:]) + 1 if v else 1)


def shot_settings(shot):
    d = dict(cfg()["defaults"])
    d.update({k: v for k, v in cfg().get("shot", {}).get(shot, {}).items()})
    return d


def tools_python():
    """Interpreter with numpy / OpenEXR / bpy. In the installed app sys.executable is the app itself, so the
    tools environment made in Connectors -> Python tools is required."""
    p = cfg().get("python", {}).get("tools")
    if p:
        return p
    if getattr(sys, "frozen", False):
        raise PVError("the Python tools environment is not set up yet: open Connectors -> Python tools -> Create environment")
    return sys.executable


def ffmpeg():
    return cfg().get("tools", {}).get("ffmpeg", "ffmpeg")


def write_shot_cfg(shot, ver):
    """The JSON the Blender scripts read. Generated from pixelverse.toml; never edited by hand."""
    s = shot_settings(shot)
    j = {"shot": shot, "version": ver, "frame_start": s["frame_start"], "frame_end": s["frame_end"], "fps": s["fps"],
         "preview_w": s["preview_w"], "preview_h": s["preview_h"], "blockout_samples": s["blockout_samples"],
         "exr_w": s["preview_w"], "exr_h": s["preview_h"], "exr_samples": s["preview_exr_samples"],
         "exr_denoise": False, "exr_depth": str(s["exr_depth"]), "exr_codec": s["exr_codec"], "seed": s["seed"],
         "device": cfg().get("blender", {}).get("device", "GPU"), "max_bounces": s["max_bounces"],
         "blockout_engine": s.get("blockout_engine", "WORKBENCH"), "film_transparent": bool(s.get("film_transparent", False))}
    d = os.path.join(ver_dir(shot, ver), "_work")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "cfg.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(j, f, indent=1)
    return p


# ------------------------------------------------------------------ subprocesses
def run(cmd, cwd=None, check=True):
    print("[pv] $", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=cwd)
    if check and r.returncode:
        raise PVError(f"command failed (exit {r.returncode}): {os.path.basename(str(cmd[0]))} ... {os.path.basename(str(cmd[1])) if len(cmd) > 1 else ''}")
    return r.returncode


def blender(script, args):
    sc = os.path.join(ROOT, "blender", script)
    b = cfg().get("blender", {})
    if b.get("mode", "bpy") == "exe":
        exe = b.get("exe", "blender")
        if not (shutil.which(exe) or os.path.exists(exe)):
            raise PVError(f"Blender not found at {exe!r}; set [blender].exe in pixelverse.toml")
        run([exe, "-b", "--python-exit-code", "1", "--python", sc, "--"] + list(args))
    else:
        run([tools_python(), sc] + list(args))


def tool(script, args):
    run([tools_python(), os.path.join(ROOT, "tools", script)] + list(args))


# ------------------------------------------------------------------ state
def state_path(shot):
    return os.path.join(shot_dir(shot), "review", "state.json")


def load_state(shot):
    p = state_path(shot)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"schema": 1, "shot": shot, "versions": {}, "renders": {}, "blockouts": {}, "looks": {}, "approvals": [],
            "notes": [], "events": []}


def save_state(st):
    p = state_path(st["shot"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, p)


def event(st, msg):
    st["events"].append({"time": now(), "msg": msg})


class Tx:
    """with Tx(shot) as st: ...  -> state is loaded, mutated, saved atomically; one writer at a time,
    across threads (RLock) and across processes (lock file, so parallel jobs cannot overwrite each other)."""
    def __init__(self, shot):
        self.shot = shot
        self.lockfile = state_path(shot) + ".lock"

    def _take(self):
        os.makedirs(os.path.dirname(self.lockfile), exist_ok=True)
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.lockfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lockfile) > 30:   # abandoned by a crashed process
                        os.remove(self.lockfile)
                        continue
                except OSError:
                    pass
                if time.time() - t0 > 60:
                    raise PVError("review state is locked by another process; try again")
                time.sleep(0.05)

    def __enter__(self):
        _lock.acquire()
        try:
            self._take()
        except BaseException:
            _lock.release()
            raise
        try:
            self.st = self.load()
        except BaseException:
            self._drop()
            raise
        return self.st

    def load(self):
        return load_state(self.shot)

    def save(self):
        save_state(self.st)

    def _drop(self):
        try:
            os.remove(self.lockfile)
        except OSError:
            pass
        _lock.release()

    def __exit__(self, et, ev, tb):
        try:
            if et is None:
                self.save()
        finally:
            self._drop()


def reserve_look_id(shot, ver):
    """Look ids are handed out under the lock, so parallel variant jobs never share one."""
    with Tx(shot) as st:
        n = st.setdefault("look_counter", {}).get(ver, 0) + 1
        st["look_counter"][ver] = n
        return f"{ver}-look{n:03d}"


# ------------------------------------------------------------------ approval gates
def live_sha(shot, ver, sha=sha256_file):
    p = blend_path(shot, ver)
    return sha(p) if os.path.exists(p) else None


# Sequence records are written by studio/sequences.py. Only what the final gate needs is read here.
def film_dir():
    return os.path.join(cfg()["_dir"], "Sequences")


_records = {}


def sequence_records():
    """Every readable sequence record, and the names of those that cannot be read."""
    good, bad = [], []
    root = film_dir()
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        p = os.path.join(root, n, "sequence.json")
        if n.startswith(".") or not os.path.isfile(p):
            continue
        try:
            s = os.stat(p)
            key = (s.st_size, s.st_mtime_ns)
            if _records.get(p, (None,))[0] != key:
                with open(p, encoding="utf-8") as f:
                    _records[p] = (key, json.load(f))
            good.append(_records[p][1])
        except (OSError, ValueError):
            bad.append(n)
    return good, bad


def sequence_info(shot):
    """What the shot's sequence says about it, or None. 'holds' keep it out of final rendering."""
    good, bad = sequence_records()
    for q in good:
        for group in ("shots", "omitted"):
            for e in q[group]:
                if (e.get("shot") or "").casefold() != shot.casefold():
                    continue
                holds = []
                if group == "omitted":
                    holds.append("the shot is no longer in the edit")
                elif not e["frames"]["confirmed"]:
                    holds.append("frame range not confirmed")
                if e["pending"]:
                    holds.append("changes not reviewed: " + ", ".join(p["what"] for p in e["pending"]))
                return {"id": q["id"], "name": q["name"], "number": e["number"], "description": e["description"],
                        "requirement": e["requirement"], "frames": e["frames"], "holds": holds}
    if bad:       # it might be in there, so it is not released
        return {"id": bad[0], "name": "", "number": "", "description": "", "requirement": "", "frames": None,
                "holds": ["cannot read the sequence record " + ", ".join(bad)]}
    return None


def movie_abs(rec):
    return os.path.join(shot_dir(rec["_shot"]), rec["movie"]) if rec else None


def _valid_approval(st, gate, ver, **must):
    for a in reversed(st["approvals"]):
        if a["gate"] == gate and a["version"] == ver and not a.get("revoked"):
            ok = all(a.get(k) == v for k, v in must.items())
            return a if ok else None
    return None


def gate_status(shot, ver, st=None, full=False):
    """Computed on every call from the files on disk, so a changed scene or preview reopens review by itself.
    full: hash every file again, as approvals and final renders must."""
    st = st or load_state(shot)
    sha = sha256_file if full else quick_sha
    live = live_sha(shot, ver, sha)
    g = {"version": ver, "scene_sha256": live, "scene": {}, "look": {}, "open_notes": 0, "released": False, "reasons": []}
    g["open_notes"] = sum(1 for n in st["notes"] if n["version"] == ver and n["status"] == "open")

    bo = st["blockouts"].get(ver)
    s = g["scene"]
    if live is None:
        s["state"] = "missing"
    elif not bo:
        s["state"] = "no_preview"
    elif bo["scene_sha256"] != live:
        s["state"] = "stale_preview"
        s["detail"] = "the .blend changed after the blockout was rendered; re-render the blockout"
    else:
        mp = os.path.join(shot_dir(shot), bo["movie"])
        cur = sha(mp) if os.path.exists(mp) else None
        if cur != bo["movie_sha256"]:
            s["state"] = "stale_preview"
            s["detail"] = "the blockout movie file changed or is missing"
        else:
            a = _valid_approval(st, "scene", ver, scene_sha256=live, preview_sha256=bo["movie_sha256"])
            if a:
                s["state"], s["approval"] = "approved", a
            else:
                old = [x for x in st["approvals"] if x["gate"] == "scene" and x["version"] == ver and not x.get("revoked")]
                s["state"] = "reopened" if old else "awaiting_review"
                if old:
                    s["detail"] = "approval no longer matches this scene/preview; review is open again"
        s["preview"] = {"movie": bo["movie"], "sha256": bo["movie_sha256"], "frames": bo["frames"], "size": bo["size"]}

    lk = g["look"]
    looks = sorted((l for l in st["looks"].values() if l["version"] == ver), key=lambda l: l["time"])

    def _look_ok(l):
        mp = os.path.join(shot_dir(shot), l["movie"])
        return l["scene_sha256"] == live and os.path.exists(mp) and sha(mp) == l["movie_sha256"]

    lk["variants"] = [{"id": l["id"], "time": l["time"], "movie": l["movie"], "movie_sha256": l["movie_sha256"], "frames": l["frames"],
                       "size": l["size"], "provider": l.get("provider", "comfy_wan_vace"), "settings": l["settings"],
                       "current": _look_ok(l),
                       "crop": (os.path.dirname(l["movie"]) + "/crop_pixel.mp4") if os.path.exists(os.path.join(shot_dir(shot), os.path.dirname(l["movie"]), "crop_pixel.mp4")) else None} for l in looks]
    if s.get("state") != "approved":
        lk["state"] = "blocked"
        lk["detail"] = "the scene gate has to be approved first"
    elif not looks:
        lk["state"] = "no_preview"
    else:
        chosen, appr = None, None
        for a in reversed(st["approvals"]):       # newest valid approval wins; it names the variant the director chose
            if a["gate"] == "look" and a["version"] == ver and not a.get("revoked"):
                l = st["looks"].get(a.get("look_id"))
                if l and _look_ok(l) and a["scene_sha256"] == live and a["preview_sha256"] == l["movie_sha256"]:
                    chosen, appr = l, a
                    break
        if chosen:
            lk["state"], lk["approval"] = "approved", appr
        else:
            chosen = looks[-1]
            if not _look_ok(chosen):
                lk["state"] = "stale_preview"
                lk["detail"] = "the look was made from a different scene version, or its file changed"
            else:
                old = [x for x in st["approvals"] if x["gate"] == "look" and x["version"] == ver and not x.get("revoked")]
                lk["state"] = "reopened" if old else "awaiting_review"
        lk["id"] = chosen["id"]
        lk["preview"] = {"movie": chosen["movie"], "sha256": chosen["movie_sha256"], "frames": chosen["frames"],
                         "size": chosen["size"], "settings": chosen["settings"]}

    g["released"] = s.get("state") == "approved" and lk.get("state") == "approved"
    if not g["released"]:
        if s.get("state") != "approved":
            g["reasons"].append(f"scene gate: {s.get('state')}")
        if lk.get("state") != "approved":
            g["reasons"].append(f"look gate: {lk.get('state')}")
    g["sequence"] = sequence_info(shot)
    if g["sequence"] and g["sequence"]["holds"]:
        g["released"] = False
        g["reasons"] += [f"sequence {g['sequence']['id']}: {x}" for x in g["sequence"]["holds"]]
    return g


def require_scene_approved(shot, ver):
    g = gate_status(shot, ver, full=True)
    if g["scene"].get("state") != "approved":
        raise PVError(f"{shot} {ver}: scene gate is '{g['scene'].get('state')}'. Render the blockout and get the director's approval first "
                      f"(python pv.py review {shot}).")
    return g


def require_released(shot, ver):
    g = gate_status(shot, ver, full=True)
    if not g["released"]:
        raise PVError(f"{shot} {ver} is NOT released for final rendering: " + "; ".join(g["reasons"]))
    return g


# ------------------------------------------------------------------ notes / approvals
def parse_frames(txt, lo, hi):
    m = re.fullmatch(r"\s*(\d+)\s*(?:[-:–]\s*(\d+))?\s*", str(txt))
    if not m:
        raise PVError(f"frame range {txt!r} is not like 24 or 24-48")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if a > b or a < lo or b > hi:
        raise PVError(f"frame range {a}-{b} is outside the shot ({lo}-{hi})")
    return a, b


CHANGE_GROUPS = ("timing", "lights", "geometry", "materials", "render", "camera")


def add_note(shot, ver, frames, text, change=(), by="director"):
    s = shot_settings(shot)
    a, b = parse_frames(frames, s["frame_start"], s["frame_end"])
    if not text.strip():
        raise PVError("a note needs text")
    bad = [c for c in change if c not in CHANGE_GROUPS]
    if bad:
        raise PVError(f"unknown element(s) {bad}; use {CHANGE_GROUPS}")
    if ver not in versions(shot):
        raise PVError(f"unknown version {ver}")
    with Tx(shot) as st:
        nid = "N%03d" % (len(st["notes"]) + 1)
        st["notes"].append({"id": nid, "version": ver, "frame_start": a, "frame_end": b, "text": text.strip(),
                            "change": list(change), "by": by, "time": now(), "status": "open", "resolved_in": None})
        event(st, f"note {nid} on {ver} frames {a}-{b} by {by}")
    return nid


def resolve_note(shot, nid, in_ver):
    with Tx(shot) as st:
        for n in st["notes"]:
            if n["id"] == nid:
                n["status"], n["resolved_in"] = "addressed", in_ver
                event(st, f"note {nid} addressed in {in_ver}")
                return
    raise PVError(f"no note {nid}")


def approve(shot, ver, gate, by, ignore_notes=False, look_id=None):
    if not by.strip():
        raise PVError("approval needs the director's name (--by)")
    g = gate_status(shot, ver, full=True)
    part = g["scene"] if gate == "scene" else g["look"]
    st0 = load_state(shot)
    if gate == "look" and look_id:
        v = next((x for x in g["look"].get("variants", []) if x["id"] == look_id), None)
        if not v or not v["current"]:
            raise PVError(f"look {look_id} is not a current preview of {ver}")
        if g["scene"].get("state") != "approved":
            raise PVError("the scene gate has to be approved first")
        part = {"state": "awaiting_review", "id": v["id"], "preview": {"sha256": v["movie_sha256"]}}
    elif part.get("state") not in ("awaiting_review", "reopened"):
        raise PVError(f"{gate} gate for {ver} is '{part.get('state')}', nothing to approve" + (f" ({part.get('detail')})" if part.get("detail") else ""))
    rec = {"gate": gate, "version": ver, "scene_sha256": g["scene_sha256"], "by": by.strip(), "time": now()}
    if gate == "scene":
        rec["preview_sha256"] = part["preview"]["sha256"]
    else:
        rec.update({"look_id": part["id"], "preview_sha256": part["preview"]["sha256"]})
    with Tx(shot) as st:       # notes are read under the lock, so one added a moment ago still counts
        still_open = [n["id"] for n in st["notes"] if n["version"] == ver and n["status"] == "open"]
        if still_open and not ignore_notes:
            raise PVError(f"{len(still_open)} open note(s) on {ver}; resolve them or approve with --ignore-notes")
        if still_open:
            rec["ignored_notes"] = still_open
        st["approvals"].append(rec)
        event(st, f"{gate} gate approved for {ver} by {rec['by']}" + (f" (look {rec['look_id']})" if gate == "look" else "")
              + (f" over open note(s) {', '.join(still_open)}" if still_open else ""))
    return rec


def revoke(shot, ver, gate, by):
    with Tx(shot) as st:
        n = 0
        for a in st["approvals"]:
            if a["gate"] == gate and a["version"] == ver and not a.get("revoked"):
                a["revoked"] = {"by": by, "time": now()}
                n += 1
        event(st, f"{gate} approval of {ver} revoked by {by} ({n})")
    return n


# ------------------------------------------------------------------ misc
def prepare_dir(path, key):
    """Frames are skipped when they exist, so a directory rendered from a different scene or setting
    is moved aside (never deleted) before rendering."""
    marker = os.path.join(path, ".pv_key")
    if os.path.isdir(path):
        old = open(marker, encoding="utf-8").read() if os.path.exists(marker) else None
        if os.listdir(path) and old != key:
            dst = f"{path}.stale-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
            os.rename(path, dst)
            print(f"[pv] existing output was made with different inputs; moved to {dst}")
    os.makedirs(path, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write(key)


def font_arg():
    for c in ("C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if os.path.exists(c):
            return "fontfile='" + c.replace(":", "\\:") + "':"
    return ""


def ffprobe():
    d, b = os.path.split(ffmpeg())
    return os.path.join(d, b.replace("ffmpeg", "ffprobe"))


def probe_movie(path):
    r = subprocess.run([ffprobe(), "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,nb_read_packets,r_frame_rate", "-of", "json", path], capture_output=True, text=True)
    if r.returncode:
        raise PVError("ffprobe failed on " + path + ": " + r.stderr[:300])
    s = json.loads(r.stdout)["streams"][0]
    return {"frames": int(s["nb_read_packets"]), "size": [int(s["width"]), int(s["height"])], "fps": s["r_frame_rate"]}
