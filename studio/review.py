"""Before and after for a whole sequence. Viewing only: nothing here approves, rejects or changes a shot.

Playback uses one small preview per shot that holds both sides in one picture, before on top and after below, so the two
can never run apart. A strip under them holds the frame's number, so the page names the frame it really shows. Previews are never used to judge pixels: a paused frame is read again from the original file."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from itertools import groupby
from uuid import uuid4

import pvcore as C
from pvcore import PVError
from studio import sequences as Q

SOURCES = {"plate": "Original plate", "edit": "Rough edit", "blockout": "Blockout", "look": "Newest AI look", "approved": "Approved AI look"}
W, H = 960, 540
BLACK = bytes(W * H * 3)
STRIP, BITS = 16, 16            # height of the number strip, and its blocks from left to right: white is 1, the highest bit comes first
NAME = re.compile(r"S\d{3,}-[a-z]+-[a-z]+-[0-9a-f]{16}\.(?:mp4|jpg)")
FORMAT = 2                      # part of every preview's name: raise it when previews are made differently
QUIET = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
# EXR holds linear light. This is the plain sRGB curve, not the project's colour settings, and the page says so.
CURVE = "if(lte(val/maxval\\,0.0031308)\\,12.92*val\\,(1.055*pow(val/maxval\\,1/2.4)-0.055)*maxval)"
EXR = f"format=gbrp16le,lutrgb=r='{CURVE}':g='{CURVE}':b='{CURVE}',"
_probed = {}


def folder(sid):
    return Q._path(sid, "review")


# ------------------------------------------------------------------ what stands on each side
def _gap(why, **more):
    return dict({"state": "gap", "why": why, "id": "", "have": 0, "holes": [], "size": None, "label": "", "notes": []}, **more)


def _ready(n, count, ident, size, label, notes=(), holes=(), **src):
    notes = list(notes)
    if count < n:
        notes.append(f"has {count} frames, the shot needs {n}")
    elif count > n:
        notes.append(f"has {count} frames, only the shot's {n} are shown")
    if holes:
        notes.append(f"{len(holes)} missing frame(s)")
    return {"state": "ok", "why": "", "id": hashlib.sha256(json.dumps(ident).encode()).hexdigest()[:16], "have": min(n, count), "holes": list(holes),
            "size": size, "label": label, "notes": notes, "_src": src}


def _plate(q, s, n):
    p = next((p for p in reversed(s["plates"]) if p["status"] == "ready"), None)
    if not p:
        return _gap("no plate registered")
    movie = p["kind"] == "movie"
    first = 1 if movie else p["first"]
    total = p["count"] if movie else p["last"] - p["first"] + 1
    more = {"plate": {"id": p["id"], "first": first, "last": first + total - 1, "start": None}}
    start = p.get("start")
    if start and start["shot"] != [n, [b - a for a, b in s["parts"]]]:
        start = None                    # the shot's length changed after a person set this
    if not start and total > n:
        return _gap(f"the plate has {total} frames, the shot {n}: say which plate frame the shot starts on", **more)
    at = start["frame"] if start else first
    more["plate"]["start"] = at
    name = os.path.basename(p["path"])
    try:
        known = Q._read(Q.plate_list(q["id"], s["uid"], p["id"]), None)
        if not known:
            return _gap("the plate was registered by an earlier version of Studio; register it again", **more)
        files = {} if movie else dict(Q.plate_frames(p["path"]))
        if {os.path.basename(f): list(Q._stamp(f)) for f in files.values() or [p["path"]]} != {k: v[:2] for k, v in known.items()}:
            return _gap("the plate's files changed, or were copied again, after it was registered; register it again", **more)
        if movie:
            src, holes, count = {"movie": p["path"], "total": total, "ranges": [[at - 1, min(at - 1 + n, total)]]}, [], total - (at - 1)
        else:
            count = first + total - at
            pics = [files.get(at + i) for i in range(min(n, count))]
            src, holes = {"files": pics}, [i for i, f in enumerate(pics) if not f]
    except (OSError, PVError):
        return _gap("the plate's files cannot be found", **more)
    src["known"] = {k: v[2] for k, v in known.items()}
    r = _ready(n, min(count, n), ["plate", p["sha256"], at, n], p["size"], f"{name}, from frame {at}", holes=holes, **src)
    if name.lower().endswith(".exr"):
        r["notes"].append("EXR shown with a plain sRGB curve, not the project's colour settings")
    elif name.lower().endswith(".dpx"):
        r["notes"].append("DPX shown as stored, without a colour conversion")
    return dict(r, **more)


def _edit(q, s, n):
    e = next((e for e in q["edits"] if e["id"] == s["edit"]), None)
    if not e or not s["parts"]:
        return _gap("not taken from a rough edit")
    review = Q._path(q["id"], "edits", e["id"], "review.mp4")
    if not os.path.isfile(review):
        return _gap("the review copy of the edit is missing")
    return _ready(n, sum(b - a for a, b in s["parts"]), ["edit", e["sha256"], s["parts"], n], e["size"], e["id"], movie=e["path"], small=review,
                  known={os.path.basename(e["path"]): e["sha256"]}, total=e["frames"], ranges=s["parts"])


def _made(shot, rec, n, label, notes):
    """A blockout or look: its movie proves which one it is, its separate frames are the picture itself."""
    movie = os.path.join(C.shot_dir(shot), rec["movie"])
    if not os.path.isfile(movie) or C.quick_sha(movie) != rec["movie_sha256"]:
        return _gap(f"{label}: its file changed or is missing")
    d = os.path.join(os.path.dirname(movie), "frames")
    files = sorted((int(m.group(1)), f) for f in os.scandir(d) if (m := re.search(r"(\d+)\.png$", f.name))) if os.path.isdir(d) else []
    if len(files) != rec["frames"]:
        return _gap(f"{label}: its separate frames are missing")
    pics = [f.path for _, f in files]
    return _ready(n, len(pics), [rec["movie_sha256"], [[f.name, *Q._stamp(f.path)] for _, f in files], n], rec["size"], label, notes, files=pics[:n])


class _Shot:
    """One shot of the sequence with everything read at most once."""

    def __init__(self, q, s):
        self.q, self.s, self.n, self.name = q, s, s["frames"]["count"], s["shot"]
        self.versions = C.versions(s["shot"]) if s["shot"] else []
        self.st = C.load_state(self.name) if self.versions else None
        self.g = {}

    def gates(self, ver):
        if ver not in self.g:
            self.g[ver] = C.gate_status(self.name, ver, self.st)
        return self.g[ver]

    def side(self, kind):
        if kind == "plate":
            return _plate(self.q, self.s, self.n)
        if kind == "edit":
            return _edit(self.q, self.s, self.n)
        if not self.versions:
            return _gap("not linked to a Studio shot" if not self.name else f"{self.name} has no scene yet")
        ver = self.versions[-1]
        if kind == "blockout":
            b = self.st["blockouts"].get(ver)
            if not b:
                return _gap(f"no blockout for {ver}")
            old = b["scene_sha256"] != self.gates(ver)["scene_sha256"]
            return _made(self.name, b, self.n, f"{ver} blockout", ["outdated: the scene changed after this blockout"] if old else [])
        if kind == "look":
            looks = self.gates(ver)["look"]["variants"]
            if not looks:
                return _gap(f"no AI look for {ver}")
            v = looks[-1]
            old = self.st["looks"][v["id"]]["scene_sha256"] != self.gates(ver)["scene_sha256"]
            return _made(self.name, self.st["looks"][v["id"]], self.n, v["id"], ["outdated: the scene changed after this look"] if old else [])
        for ver in reversed(self.versions):
            k = self.gates(ver)["look"]
            if k["state"] == "approved":
                return _made(self.name, self.st["looks"][k["id"]], self.n, f"{k['id']}, approved by {k['approval']['by']}", [])
        return _gap("no approved AI look")

    def flags(self):
        s, out = self.s, []
        if not s["frames"]["confirmed"]:
            out.append("frame count not confirmed")
        out += [f"{p['what']} ({p['from']}), not reviewed" for p in s["pending"]]
        if s["treatments"] is not None and set(s["treatments"]) != set(self.q["treatments"]):
            out.append("own treatment: " + (", ".join(Q.TREATMENTS[t] for t in s["treatments"]) or "none"))
        if self.versions:
            n = self.gates(self.versions[-1])["open_notes"]
            if n:
                out.append(f"{n} open note(s)")
        return out


def _name(s, a, b, x, y):
    key = hashlib.sha256(json.dumps([FORMAT, x["id"], y["id"], s["frames"]["count"]]).encode()).hexdigest()[:16]
    return f"{s['uid']}-{a}-{b}-{key}"


def _fps(q):
    e = next((e for e in q["edits"] if e["id"] == q["active"]), None)
    if e:
        return Fraction(e["fps"])
    first = next((s["shot"] for s in q["shots"] if s["shot"] and C.versions(s["shot"])), None)
    return Fraction(str(C.shot_settings(first)["fps"] if first else C.cfg()["defaults"]["fps"]))


def _sides(q, a, b):
    """Without a choice: the oldest picture there is against the newest."""
    if not a:
        a = "plate" if any(p["status"] == "ready" for s in q["shots"] for p in s["plates"]) else "edit" if q["active"] else "blockout"
    if not b:
        b = "look" if any(s["shot"] and C.versions(s["shot"]) and C.load_state(s["shot"])["looks"] for s in q["shots"]) else "blockout"
    if a not in SOURCES or b not in SOURCES:
        raise PVError("choose both sides from the list")
    return a, b


def _collect(sid, a, b):
    q = Q.read_sequence(sid)
    a, b = _sides(q, a, b)
    rows = []
    for s in q["shots"]:
        one = _Shot(q, s)
        x = one.side(a)
        y = x if a == b else one.side(b)
        rows.append((one, x, y, _name(s, a, b, x, y)))
    return q, a, b, rows


def view(sid, a=None, b=None):
    q, a, b, rows = _collect(sid, a, b)
    root, shots, at = folder(sid), [], 0
    show = lambda x: {k: v for k, v in x.items() if k != "_src"}
    for one, x, y, name in rows:
        p, state, error = os.path.join(root, name), "none", ""
        if "ok" in (x["state"], y["state"]):
            state = "ready" if os.path.isfile(p + ".mp4") else "missing"
            if state == "missing" and os.path.isfile(p + ".txt"):
                state = "failed"
                with open(p + ".txt", encoding="utf-8") as f:
                    error = f.read(500)
        shape = [z["size"][0] / z["size"][1] for z in (x, y) if z["size"]]
        flags = one.flags()
        if len(shape) == 2 and abs(shape[0] / shape[1] - 1) > 0.01:
            flags.append("the two pictures have different shapes, so edges may not meet")
        shots.append({"uid": one.s["uid"], "number": one.s["number"], "shot": one.name if one.versions else None, "description": one.s["description"],
                      "start": at, "count": one.n, "a": show(x), "b": show(y), "preview": {"state": state, "name": name, "error": error}, "flags": flags})
        at += one.n
    fps = _fps(q)
    return {"id": q["id"], "name": q["name"], "rev": q["rev"], "sources": SOURCES, "a": a, "b": b, "fps": [fps.numerator, fps.denominator], "lead": _lead(fps), "frames": at, "shots": shots}


# ------------------------------------------------------------------ reading pictures
def _prove(src, path):
    """The file about to be shown is the registered one, byte for byte. Sizes and times alone are not proof."""
    known, sha = src.get("known"), C.sha256_file if "files" in src else C.quick_sha      # a movie is large, so it is read again only when its size or time changed
    if known and (not os.path.isfile(path) or sha(path) != known.get(os.path.basename(path))):
        raise PVError(f"{os.path.basename(path)} is not the file that was registered")


def _probe(path):
    """The colours the movie names, and the time of every frame. The stated frame rate is not proof of even timing."""
    key = Q._stamp(path)
    if _probed.get(path, (None,))[0] != key:
        safe = ["-format_whitelist", Q.SAFE_INPUT[3], "-select_streams", "v:0"]
        i = Q._ffprobe(path, *safe, "-show_entries", "stream=height,color_space,pix_fmt")
        r = subprocess.run([C.ffprobe(), "-v", "error", "-protocol_whitelist", "file", *safe, "-show_entries", "packet=pts_time,flags", "-of", "json", path],
                           capture_output=True, encoding="utf-8", errors="replace", **QUIET)
        d = json.loads(r.stdout or "{}")
        try:
            i["times"] = sorted(float(p["pts_time"]) for p in d["packets"] if "D" not in p["flags"])
        except (KeyError, ValueError):
            i["times"] = []             # no usable times: frames are counted from the start instead
        _probed[path] = (key, i)
    return _probed[path][1]


def _movie(path, first, total, height=None):
    """FFmpeg input and filter that begin at frame `first` (0 is the first) of a movie with `total` frames."""
    i = _probe(path)
    untagged = i.get("color_space", "unknown") in ("unknown", "reserved") and not i["pix_fmt"].startswith(("gbr", "rgb", "bgr"))
    matrix = "scale=in_color_matrix=bt709," if untagged and (height or int(i["height"])) >= 720 else ""
    t = i["times"]
    if not first:
        return [*Q.SAFE_INPUT, "-i", path], matrix
    if len(t) == total and t[first] > t[first - 1]:
        return ["-seek_timestamp", "1", "-ss", f"{(t[first - 1] + t[first]) / 2:.6f}", *Q.SAFE_INPUT, "-i", path], matrix
    return [*Q.SAFE_INPUT, "-i", path], f"select='gte(n\\,{first})'," + matrix


def _decode(args, vf, count):
    """Exactly `count` small pictures, or an error."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen([C.ffmpeg(), "-nostdin", "-v", "error", *args, "-an", "-frames:v", str(count), "-fps_mode", "passthrough", "-vf",
                              vf + f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=err, bufsize=len(BLACK), **QUIET)
        try:
            for i in range(count):
                pic = p.stdout.read(len(BLACK))
                if len(pic) != len(BLACK):
                    p.wait()
                    err.seek(0)
                    raise PVError(f"only {i} of {count} frames could be read. " + err.read().decode("utf-8", "replace").strip()[-300:])
                yield pic
        finally:
            p.stdout.close()
            p.kill()
            p.wait()


def _runs(files):
    """Neighbouring files whose numbers follow on, so that FFmpeg can read them in one go. None stands for a missing frame."""
    def split(item):
        m = re.fullmatch(r"(.*?)(\d+)(\.\w+)", os.path.basename(item[1])) if item[1] else None
        return (m.group(1), len(m.group(2)), m.group(3), int(m.group(2)) - item[0]) if m else None
    for key, group in groupby(enumerate(files), split):
        yield key, [f for _, f in group]


def pictures(side, n):
    """The shot's n frames in order, small, with None where there is no picture."""
    src, sent = side.get("_src"), 0
    if src and "files" in src:
        for key, files in _runs(src["files"]):
            if key is None:
                yield from [None] * len(files)
            else:
                for f in files:
                    _prove(src, f)
                exr = key[2].lower() == ".exr"
                pattern = os.path.join(os.path.dirname(files[0]).replace("%", "%%"), key[0].replace("%", "%%") + f"%0{key[1]}d" + key[2])
                number = int(re.search(r"(\d+)\.\w+$", files[0]).group(1))
                yield from _decode(["-protocol_whitelist", "file", "-f", "image2", "-start_number", str(number), "-i", pattern], EXR if exr else "", len(files))
            sent += len(files)
    elif src:
        if "small" not in src:
            _prove(src, src["movie"])
        for x, y in src["ranges"]:
            y = min(y, x + n - sent)
            if y > x:
                yield from _decode(*_movie(src.get("small") or src["movie"], x, src["total"], side["size"][1]), y - x)
                sent += y - x
    yield from [None] * (n - sent)


# ------------------------------------------------------------------ previews
def _lead(fps):
    """Half a second before the first frame. A player needs time to get going, so the next shot starts early and unseen."""
    return int(fps / 2) + 1


def _strip(i):
    block = W // BITS * 3
    return b"".join((b"\xff" if i >> b & 1 else b"\0") * block for b in reversed(range(BITS))) * STRIP


def _build(path, x, y, n, fps):
    lead = _lead(fps)
    if n >> BITS - 1:
        raise PVError("the shot is too long for a preview")
    tmp = f"{path}.{uuid4().hex[:8]}.partial"
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen([C.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{2 * H + STRIP}", "-r", str(fps), "-i", "-",
                              "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", "8", "-bf", "0",
                              "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", "-f", "mp4", tmp + ".mp4"],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, **QUIET)
        try:
            mid = None
            for i, (one, two) in enumerate(zip(pictures(x, n), pictures(y, n), strict=True)):
                both = (one or BLACK) + (two or BLACK)
                for k in range(0 if i else lead):               # the run-in repeats the first frame; its numbers begin at half the range
                    p.stdin.write(both + _strip((1 << BITS - 1) + k))
                p.stdin.write(both + _strip(i))
                if i == n // 2:
                    mid = both
            p.stdin.close()
            if p.wait():
                err.seek(0)
                raise PVError("the preview could not be written: " + err.read().decode("utf-8", "replace").strip()[-300:])
            if C.probe_movie(tmp + ".mp4")["frames"] != n + lead:
                raise PVError("the preview does not have the shot's number of frames")
            subprocess.run([C.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{2 * H}", "-i", "-", "-vf", "scale=480:540",
                            "-q:v", "4", tmp + ".jpg"], input=mid, check=True, **QUIET)
            os.replace(tmp + ".jpg", path + ".jpg")
            os.replace(tmp + ".mp4", path + ".mp4")
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            try:
                p.stdin.close()
            except OSError:
                pass
            for ext in (".mp4", ".jpg"):
                _remove(tmp + ext)


def _remove(path):
    try:
        os.remove(path)
    except OSError:                     # gone already, or still open in a player: the next build tries again
        pass


def build(sid, a, b):
    """Makes the previews that are missing. A change to one shot rebuilds one preview."""
    q, a, b, rows = _collect(sid, a, b)
    root, fps = folder(sid), _fps(q)
    os.makedirs(root, exist_ok=True)
    keep = {name for *_, name in rows}
    for f in os.scandir(root):
        old = NAME.fullmatch(f.name) or f.name.endswith(".txt")
        if old and f"-{a}-{b}-" in f.name and f.name[:-4] not in keep or ".partial." in f.name and time.time() - f.stat().st_mtime > 3600:
            _remove(f.path)
    todo = [r for r in rows if "ok" in (r[1]["state"], r[2]["state"]) and not os.path.isfile(os.path.join(root, r[3] + ".mp4"))]
    failed = []

    def work(row):
        one, x, y, name = row
        path = os.path.join(root, name)
        try:
            _build(path, x, y, one.n, fps)
            _remove(path + ".txt")
            print(f"[pv] {one.s['number']}: preview ready, {one.n} frames", flush=True)
        except Exception as e:
            failed.append(one.s["number"])
            msg = str(e) if isinstance(e, PVError) else f"{type(e).__name__}: {e}"
            with open(path + ".txt", "w", encoding="utf-8") as f:
                f.write(msg[:500])
            print(f"[pv] {one.s['number']}: {msg}", flush=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(work, todo))
    if failed:
        raise PVError("no preview for " + ", ".join(sorted(failed)) + "; the reason is shown at the shot")
    print(f"[pv] {len(todo)} preview(s) made, {len(rows) - len(todo)} needed no work", flush=True)


# ------------------------------------------------------------------ the original frame
def pixel(sid, uid, kind, i, seen):
    """One frame at its full size, straight from the original. `seen` is what the page shows: anything else is refused."""
    if kind not in SOURCES:
        raise PVError("no such side")
    q = Q.read_sequence(sid)
    side = _Shot(q, Q._find(q["shots"], "uid", uid, "shot")).side(kind)
    if side["state"] != "ok" or side["id"] != seen:
        raise PVError("this picture changed after the page was loaded; load the page again")
    if not 0 <= i < side["have"] or i in side["holes"]:
        raise PVError("there is no picture for this frame")
    src = side["_src"]
    if "files" in src:
        path = src["files"][i]
        _prove(src, path)
        ext = os.path.splitext(path)[1].lower()
        if ext in (".png", ".jpg", ".jpeg"):
            with open(path, "rb") as f:
                return f.read(), "image/png" if ext == ".png" else "image/jpeg"
        args, vf = ["-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none", "-i", path], EXR if ext == ".exr" else ""
    else:
        _prove(src, src["movie"])
        for x, y in src["ranges"]:
            if i < y - x:
                break
            i -= y - x
        args, vf = _movie(src["movie"], x + i, src["total"])
    with Q._images:
        r = subprocess.run([C.ffmpeg(), "-nostdin", "-v", "error", *args, "-frames:v", "1", "-fps_mode", "passthrough", "-vf", vf + "format=rgb24",
                            "-c:v", "png", "-compression_level", "1", "-f", "image2pipe", "-"], capture_output=True, timeout=300, **QUIET)
    if r.returncode or not r.stdout:
        raise PVError("this frame cannot be read: " + r.stderr.decode("utf-8", "replace").strip()[-200:])
    return r.stdout, "image/png"
