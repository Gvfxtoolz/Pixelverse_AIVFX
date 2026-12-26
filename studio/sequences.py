"""Reels, sequences, rough edit intake and plates.

Records are files in <workspace>/Sequences: film.json keeps the reels and their order, and each sequence has its own
sequence.json. Client files are only read, never copied, moved or changed. Nothing becomes a shot until a named person
has decided every row of the edit."""
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import threading
from collections import Counter
from fractions import Fraction
from uuid import uuid4

import pvcore as C
from pvcore import PVError

TREATMENTS = {"background": "Background replacement", "face": "Hero face touch-up", "cleanup": "Cleanup", "full_cg": "Full CG replacement"}
NEEDS_PLATE = {"background", "face", "cleanup"}
MOVIES = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".mxf", ".m4v")
IMAGES = (".exr", ".dpx", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
SAFE_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", "mov,avi,matroska,webm,mxf"]
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{1,23}")
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)", re.I)
THRESHOLD = 0.3
WEAK = 0.03
SHORT = 4
_images = threading.Semaphore(2)


# ------------------------------------------------------------------ records
def _path(*parts):
    return os.path.join(C.film_dir(), *parts)


def _read(path, empty):
    if not os.path.exists(path):
        return empty
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def read_film():
    return _read(_path("film.json"), {"schema": 1, "reels": [], "reel_count": 0})


def read_sequence(sid):
    if not CODE.fullmatch(str(sid)) or not os.path.isfile(_path(sid, "sequence.json")):
        raise PVError("unknown sequence")
    return _read(_path(sid, "sequence.json"), None)


class Film(C.Tx):
    """One writer at a time for the whole film, so a shot can never end up in two sequences.
    Every opened sequence is saved with a new revision; a page that shows an older one is told to refresh."""
    def __init__(self):
        self.lockfile = _path(".lock")

    def load(self):
        self.film, self.film_before, self.open, self.quiet = read_film(), json.dumps(read_film()), {}, False
        return self

    def save(self):
        for sid, q in self.open.items():
            q["rev"] += not self.quiet      # a finished read changes nothing a person may be editing
            _write(_path(sid, "sequence.json"), q)
        if json.dumps(self.film) != self.film_before:
            _write(_path("film.json"), self.film)

    def sequence(self, sid, rev=None):
        q = self.open.get(sid) or read_sequence(sid)
        if rev is not None and rev != q["rev"]:
            raise PVError("this sequence was changed elsewhere, so nothing was saved. Close any open dialog and start again from the latest version")
        self.open[sid] = q
        return q


def _log(q, by, msg):
    q["events"].append({"time": C.now(), "by": by, "msg": msg})


def text(d, key, limit, need=False):
    v = d.get(key)
    v = "" if v is None else v
    if not isinstance(v, str) or len(v) > limit or (need and not v.strip()):
        raise PVError(f"enter {key.replace('_', ' ')} (up to {limit} characters)" if need else f"{key.replace('_', ' ')} is too long (maximum {limit})")
    return v.strip()


def who(d):
    if not str(d.get("by") or "").strip():
        raise PVError("enter your name first")
    return text(d, "by", 80, True)


def treatments(v, inherit=False):
    """None means: as set for the sequence."""
    if v is None and inherit:
        return None
    if not isinstance(v, list) or any(t not in TREATMENTS for t in v):
        raise PVError("choose treatments from the list")
    return [t for t in TREATMENTS if t in v]


def count_of(v, name="frames"):
    if v in (None, ""):
        return None
    if type(v) is bool or not re.fullmatch(r"\d{1,7}", str(v)) or not int(v):
        raise PVError(f"{name} must be a whole number above 0, or empty")
    return int(v)


def _find(items, key, value, what):
    for x in items:
        if x[key] == value:
            return x
    raise PVError(f"unknown {what}; refresh the page")


def _step(items, item, by):
    if by not in (-1, 1):
        raise PVError("move one place at a time")
    i = items.index(item)
    if 0 <= i + by < len(items):
        items[i], items[i + by] = items[i + by], items[i]


# ------------------------------------------------------------------ reading client files
def _ffprobe(path, *args):
    r = subprocess.run([C.ffprobe(), "-v", "error", "-protocol_whitelist", "file", *args, "-of", "json", path],
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise PVError(f"cannot read {os.path.basename(path)}: {r.stderr.strip()[-200:]}")
    streams = json.loads(r.stdout).get("streams") or []
    if not streams:
        raise PVError(f"{os.path.basename(path)} has no picture")
    return streams[0]


def _rate(s):
    try:
        r = Fraction(s)
    except (ValueError, ZeroDivisionError):
        r = Fraction(0)
    if not 1 <= r <= 240:
        raise PVError(f"unsupported frame rate {s}")
    return r


def _stamp(path):
    s = os.stat(path)
    return s.st_size, s.st_mtime_ns


def timecode(tc, fps, drop):
    """Frame number of a timecode. Timecode counts in whole rates: 23.976 counts as 24."""
    h, m, s, f = (int(x) for x in re.split(r"[:;.]", tc))
    base = round(fps)
    if m > 59 or s > 59 or f >= base:
        raise PVError(f"timecode {tc} does not fit {float(fps):.3f} frames per second; the edit list may be for another rate")
    n = ((h * 60 + m) * 60 + s) * base + f
    if drop:
        if base % 30:
            raise PVError("this edit list uses drop-frame timecode, which only exists at 29.97 and 59.94")
        minutes = h * 60 + m
        n -= base // 15 * (minutes - minutes // 10)
    return n


EVENT = re.compile(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(C|D|K\S*|W\d+)(?:\s+(\d+))?\s+" + r"\s+".join([r"(\d\d[:;.]\d\d[:;.]\d\d[:;.]\d\d)"] * 4) + r"\s*$")


def parse_edl(body, fps):
    """Picture events of a CMX 3600 edit list, and what could not be used."""
    drop, events, notes, last = False, [], [], None
    for line in body.splitlines():
        up = line.strip().upper()
        if up.startswith("FCM:"):
            drop = "NON" not in up
            continue
        m = EVENT.match(line)
        if m:
            num, reel, track, kind, _, *tcs = m.groups()
            last = None
            if "V" not in track.upper() and track.upper() != "B":
                continue
            if re.search(r"V([2-9]|1\d)", track.upper()):
                notes.append(f"event {num} is on picture track {track} and was left out")
                continue
            a, b, start, end = (timecode(t, fps, drop or ";" in t) for t in tcs)
            if end <= start:
                continue          # the first half of a dissolve has no length of its own
            last = {"event": num, "reel": reel, "clip": "", "source": [tcs[0], tcs[1]], "start": start, "end": end,
                    "speed": None if b - a == end - start else round((b - a) / (end - start), 4), "transition": kind != "C"}
            events.append(last)
        elif last and up.startswith("M2"):
            v = re.match(r"M2\s+\S+\s+(-?\d+(?:\.\d+)?)", up)
            if v and abs(float(v.group(1)) - float(fps)) > 0.05:
                last["speed"] = round(float(v.group(1)) / float(fps), 4)
        elif last and ("TO CLIP NAME:" in up or ("FROM CLIP NAME:" in up and not last["clip"])):      # a dissolve names both
            last["clip"] = line.split(":", 1)[1].strip()[:200]
    if not events:
        raise PVError("no picture events found. Export the edit list as CMX 3600 EDL")
    return events, notes


COLUMNS = {"number": ("shot", "shot number", "shot no", "shot num", "shot code", "shot id", "shot name", "vfx shot", "vfx id", "number", "name"),
           "description": ("description", "shot description", "desc", "action"),
           "requirement": ("requirement", "requirements", "vfx requirement", "vfx requirements", "vfx notes", "vfx", "notes", "work", "brief"),
           "frames": ("frames", "frame count", "duration frames", "duration", "length", "cut length")}


def parse_list(raw):
    """A shot list saved as CSV. Shot numbers stay exactly as written."""
    try:
        body = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        body = raw.decode("cp1252", "replace")
    if "\0" in body:
        raise PVError("this is not a CSV file. In the spreadsheet choose Save as, then CSV")
    try:
        kind = csv.Sniffer().sniff(body[:4000], ",;\t")
    except csv.Error:
        kind = csv.excel
    rows = [r for r in csv.reader(io.StringIO(body, newline=""), kind) if any(c.strip() for c in r)]
    if not rows:
        raise PVError("the shot list is empty")
    head = [re.sub(r"[^a-z0-9]+", " ", c.lower()).strip() for c in rows[0]]
    at = {k: next((head.index(n) for n in names if n in head), None) for k, names in COLUMNS.items()}
    if at["number"] is None:
        raise PVError("the shot list needs a heading row with a Shot column; found: " + ", ".join(c.strip() for c in rows[0])[:200])
    if len(rows) > 2001:
        raise PVError("the shot list has more than 2000 rows")
    out = []
    for r in rows[1:]:
        cell = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in at.items()}
        if not cell["number"]:
            continue
        whole = re.fullmatch(r"\d{1,7}", cell["frames"])
        out.append({"number": cell["number"][:60], "description": cell["description"][:1000], "requirement": cell["requirement"][:2000],
                    "frames": (int(cell["frames"]) or None) if whole else None, "frames_text": "" if whole else cell["frames"][:40]})
    if not out:
        raise PVError("the shot list has no shot numbers")
    return out


def _pick(path, exts, what):
    if not isinstance(path, str) or not os.path.isabs(path) or not os.path.isfile(path) or not path.lower().endswith(exts):
        raise PVError(f"choose an existing {what}")
    return os.path.normpath(path)


def _small(path, exts, what):
    path = _pick(path, exts, what)
    if os.path.getsize(path) > 5_000_000:
        raise PVError(f"the {what} is larger than 5 MB")
    with open(path, "rb") as f:
        return path, f.read()


# ------------------------------------------------------------------ jobs (pv.py sequence-edit / sequence-plate)
def scan_edit(sid, eid):
    """Hash the rough edit, make a silent review copy that keeps every frame number, and suggest cuts."""
    try:
        _scan_edit(sid, eid)
    except PVError as e:
        _failed(sid, eid, str(e))
        raise
    except Exception as e:
        _failed(sid, eid, f"{type(e).__name__}: {e}")
        raise


def _failed(sid, eid, msg):
    with Film() as f:
        f.quiet = True
        e = _find(f.sequence(sid)["edits"], "id", eid, "edit")
        if e["status"] == "reading":
            e["status"], e["error"] = "failed", msg[:400]


def _scan_edit(sid, eid):
    src = _find(read_sequence(sid)["edits"], "id", eid, "edit")["path"]
    before = _stamp(src)
    print("[pv] reading", src, flush=True)
    sha = C.sha256_file(src)
    info = _ffprobe(src, "-format_whitelist", SAFE_INPUT[3], "-select_streams", "v:0", "-show_entries",
                    "stream=width,height,r_frame_rate,avg_frame_rate:stream_tags=timecode")
    fps = _rate(info["r_frame_rate"])
    out = _path(sid, "edits", eid)
    os.makedirs(out, exist_ok=True)
    tmp = os.path.join(out, uuid4().hex + ".partial.mp4")
    graph = (f"[0:v:0]setpts=N/({fps}*TB),split[a][b];[a]scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2[p];"
             "[b]scale=320:-2,select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file=-[s]")
    try:
        r = subprocess.run([C.ffmpeg(), "-nostdin", "-v", "error", *SAFE_INPUT, "-i", src, "-filter_complex", graph,
                            "-map", "[p]", "-an", "-fps_mode", "passthrough", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "12", "-bf", "0",
                            "-crf", "22", "-movflags", "+faststart", tmp, "-map", "[s]", "-fps_mode", "passthrough", "-f", "null", "-"],
                           capture_output=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        scores = [round(float(x), 4) for x in re.findall(r"lavfi\.scene_score=([\d.]+)", r.stdout)]
        if r.returncode or not scores:
            raise PVError("FFmpeg cannot read this movie: " + (r.stderr.strip()[-300:] or "no frames"))
        made = _ffprobe(tmp, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets")
        if int(made["nb_read_packets"]) != len(scores):
            raise PVError("the review copy does not have the same number of frames as the movie")
        if _stamp(src) != before:
            raise PVError("the movie changed while it was being read; try again when it is finished")
        os.replace(tmp, os.path.join(out, "review.mp4"))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    _write(os.path.join(out, "scores.json"), scores)
    notes = []
    if r.stderr.strip():
        notes.append("FFmpeg reported damaged picture data. Check the movie before trusting its frame numbers.")
    if _rate(info.get("avg_frame_rate") or info["r_frame_rate"]) != fps:
        notes.append("The movie has a variable frame rate, so cut lengths may not match the edit.")
    with Film() as f:
        f.quiet = True
        q = f.sequence(sid)
        e = _find(q["edits"], "id", eid, "edit")
        if e["status"] != "reading":
            return
        e.update(status="draft", error="", sha256=sha, bytes=before[0], frames=len(scores), fps=str(fps), size=[int(info["width"]), int(info["height"])],
                 timecode=(info.get("tags") or {}).get("timecode", ""), notes=notes)
        _set_cuts(e, _suggest(scores, THRESHOLD), "picture", {"threshold": THRESHOLD, "possible": _possible(scores, THRESHOLD)})
        _log(q, "Studio", f"{eid}: read {len(scores)} frames, suggested {len(e['rows'])} cuts")
    print(f"[pv] {sid} {eid}: {len(scores)} frames, {len(e['rows'])} suggested cuts", flush=True)


def _suggest(scores, threshold):
    cuts = [0] + [i for i, s in enumerate(scores) if i and s >= threshold] + [len(scores)]
    return [{"start": a, "end": b} for a, b in zip(cuts, cuts[1:])]


def _possible(scores, threshold):
    """Weaker changes that still stand out from the frames around them: cuts the threshold may have missed."""
    out = []
    for i, s in enumerate(scores):
        if i and WEAK <= s < threshold:
            around = sorted(scores[max(1, i - 12):i] + scores[i + 1:i + 13])
            if not around or s > 5 * around[len(around) // 2]:
                out.append(i)
    return out


def _new_row(e, start, end, **more):
    e["row_count"] = e.get("row_count", 0) + 1
    return dict({"id": e["row_count"], "start": start, "end": end, "number": "", "description": "", "requirement": "", "treatments": None,
                 "given": None, "split": False, "source": None, "filled": "", "status": "draft", "by": "", "time": "", "reason": ""}, **more)


def _set_cuts(e, spans, how, detail):
    e["rows"] = [_new_row(e, s["start"], s["end"], source=s.get("source")) for s in spans]
    e["cuts"] = dict(detail, by=how)
    _fill(e)


def _fill(e):
    """Same number of cuts and list entries: fill the drafts in order. A person still confirms each one."""
    if len(e["list"]) == len(e["rows"]):
        for r, x in zip(e["rows"], e["list"]):
            if r["status"] == "draft" and not r["number"]:
                r.update(number=x["number"], description=x["description"], requirement=x["requirement"], given=x["frames"], filled="list order")


def scan_plate(sid, uid, pid):
    try:
        rec = _scan_plate(sid, uid, pid)
    except Exception as e:
        rec = {"status": "failed", "error": (str(e) if isinstance(e, PVError) else f"{type(e).__name__}: {e}")[:400]}
        _save_plate(sid, uid, pid, rec)
        raise
    _save_plate(sid, uid, pid, rec)
    print(f"[pv] plate {pid}: {rec['count']} frames", flush=True)


def plate_list(sid, uid, pid):
    """Size, time and hash of every file of a registered plate, so that a later change to any of them is noticed."""
    return _path(sid, "plates", f"{uid}-{pid}.json")


def _save_plate(sid, uid, pid, rec):
    with Film() as f:
        f.quiet = True
        q = f.sequence(sid)
        p = _find(_find(q["shots"] + q["omitted"], "uid", uid, "shot")["plates"], "id", pid, "plate")
        if p["status"] == "reading":
            files = rec.pop("files", None)
            if files:
                _write(plate_list(sid, uid, pid), files)
            p.update(rec)


def _scan_plate(sid, uid, pid):
    q = read_sequence(sid)
    path = _find(_find(q["shots"] + q["omitted"], "uid", uid, "shot")["plates"], "id", pid, "plate")["path"]
    print("[pv] reading plate", path, flush=True)
    if path.lower().endswith(MOVIES):
        before, sha = _stamp(path), C.sha256_file(path)
        info = _ffprobe(path, "-format_whitelist", SAFE_INPUT[3], "-select_streams", "v:0", "-count_packets",
                        "-show_entries", "stream=width,height,nb_read_packets,r_frame_rate")
        if _stamp(path) != before:
            raise PVError("the plate changed while it was being read; try again when it is finished")
        for s in C.sequence_records()[0]:
            if any(e.get("sha256") == sha for e in s["edits"]):
                raise PVError("this file is a rough edit with burned-in text, so it cannot be a plate")
        return {"status": "ready", "error": "", "kind": "movie", "count": int(info["nb_read_packets"]), "first": None, "last": None, "missing": [],
                "missing_count": 0, "size": [int(info["width"]), int(info["height"])], "bytes": before[0], "sha256": sha, "fps": info["r_frame_rate"],
                "files": {os.path.basename(path): [*before, sha]}}
    files = plate_frames(path)
    numbers = [n for n, _ in files]
    missing = sorted(set(range(numbers[0], numbers[-1] + 1)) - set(numbers)) if numbers[-1] - numbers[0] < 200_000 else []
    digest, total, kept = hashlib.sha256(), 0, {}
    for n, p in files:
        before = _stamp(p)
        if not before[0]:
            raise PVError(f"{os.path.basename(p)} is empty")
        sha = C.sha256_file(p)
        digest.update(f"{os.path.basename(p)} {sha}\n".encode())
        kept[os.path.basename(p)] = [*before, sha]
        if _stamp(p) != before:
            raise PVError("the plate changed while it was being read; try again when it is finished")
        total += before[0]
    info = _ffprobe(files[0][1], "-select_streams", "v:0", "-show_entries", "stream=width,height")
    return {"status": "ready", "error": "", "kind": "frames", "count": len(files), "first": numbers[0], "last": numbers[-1], "missing": missing[:50],
            "missing_count": numbers[-1] - numbers[0] + 1 - len(numbers), "size": [int(info["width"]), int(info["height"])], "bytes": total,
            "sha256": digest.hexdigest(), "fps": None, "files": kept}


def plate_frames(path):
    """All numbered frames that belong with the chosen one, in order."""
    m = re.fullmatch(r"(.*?)(\d+)(\.\w+)", os.path.basename(path))
    if not m:
        raise PVError("the plate's file name has no frame number. Choose one frame of an image sequence, or a movie")
    same = re.compile(re.escape(m.group(1)) + r"(\d+)" + re.escape(m.group(3)), re.I)
    folder, found = os.path.dirname(path), {}
    for n in os.listdir(folder):
        k = same.fullmatch(n)
        if k:
            if int(k.group(1)) in found:
                raise PVError(f"frame {int(k.group(1))} is there twice: {n} and {os.path.basename(found[int(k.group(1))])}")
            found[int(k.group(1))] = os.path.join(folder, n)
    return sorted(found.items())


def frame_image(sid, eid, frame):
    """One frame of the review copy, large enough to read burned-in text."""
    e = _find(read_sequence(sid)["edits"], "id", eid, "edit")
    if not 0 <= frame < e.get("frames", 0):
        raise PVError("no such frame")
    movie, out = _path(sid, "edits", eid, "review.mp4"), _path(sid, "edits", eid, "frames", f"{frame:07d}.jpg")
    if not os.path.isfile(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = out[:-4] + "." + uuid4().hex + ".jpg"
        with _images:
            try:
                r = subprocess.run([C.ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{max(0, frame - 0.5) / float(Fraction(e['fps'])):.6f}", "-i", movie,
                                    "-frames:v", "1", "-q:v", "3", tmp], capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode or not os.path.isfile(tmp):
                    raise PVError("cannot read this frame")
                os.replace(tmp, out)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
    with open(out, "rb") as f:
        return f.read()


def review_movie(sid, eid):
    _find(read_sequence(sid)["edits"], "id", eid, "edit")
    return _path(sid, "edits", eid), "review.mp4"


# ------------------------------------------------------------------ checks shown beside the rows
def _tail(number):
    m = re.fullmatch(r"(.*?)(\d+)(\D*)", number)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


def row_flags(e):
    """Per row what a person should look at, and what concerns the whole edit. Flags never change a shot number."""
    flags, issues = {r["id"]: [] for r in e["rows"]}, []
    used = [r for r in e["rows"] if r["number"] and r["status"] != "skipped"]
    times = Counter(r["number"] for r in used)
    listed = {x["number"]: x for x in e["list"]}
    alike = {}
    for n in times:
        alike.setdefault(re.sub(r"[\s_\-.]+", "", n).casefold(), []).append(n)
    for r in e["rows"]:
        add, length = flags[r["id"]].append, r["end"] - r["start"]
        if r["given"] and not r["split"] and times[r["number"]] < 2 and r["given"] != length:
            add(f"{r['given']} frames given, the cut has {length}")
        if length <= SHORT:
            add("very short: a flash frame or a false cut?")
        inside = [n + 1 for n in e["cuts"].get("possible", []) if r["start"] < n < r["end"]]
        if inside:
            add("possible missed cut at frame " + ", ".join(map(str, inside[:3])) + (" and more" if len(inside) > 3 else "") + " of the edit")
        s = r["source"]
        if s:
            if s["speed"] is not None:
                add(f"retimed to {s['speed'] * 100:.0f}% speed")
            if s["transition"]:
                add("starts with a dissolve or wipe")
            if s["reel"].upper() in ("BL", "BLACK"):
                add("black in the edit list")
        elif e["cuts"]["by"] == "edl":
            add("not in the edit list")
        if r["number"] and r["status"] != "skipped":
            if times[r["number"]] > 1:
                add("shot split across cuts" if r["split"] else "same shot number on another cut")
            near = [n for n in alike[re.sub(r"[\s_\-.]+", "", r["number"]).casefold()] if n != r["number"]]
            if near:
                add("nearly the same number as " + ", ".join(near))
            if listed and r["number"] not in listed:
                add("not in the shot list")
    if listed and used:
        rest = [n for n in listed if n not in times]
        if rest:
            issues.append("In the shot list but not in the cut: " + ", ".join(rest[:30]) + (" and more" if len(rest) > 30 else ""))
        twice = [n for n, k in Counter(x["number"] for x in e["list"]).items() if k > 1]
        if twice:
            issues.append("More than once in the shot list: " + ", ".join(twice[:30]))
        odd = [x["number"] for x in e["list"] if x["frames_text"]]
        if odd:
            issues.append("Frame count in the shot list is not a whole number for: " + ", ".join(odd[:30]))
    groups = {}
    for n in times:
        t = _tail(n)
        if t:
            groups.setdefault((t[0], t[2]), set()).add(t[1])
    for (a, z), values in groups.items():
        v = sorted(values)
        steps = Counter(y - x for x, y in zip(v, v[1:]))
        if len(v) > 2:
            usual = max(steps, key=lambda s: (steps[s], -s))
            gaps = [(x, y) for x, y in zip(v, v[1:]) if y - x > usual]
            if gaps:
                names = {_tail(n)[1]: n for n in times if _tail(n) and (_tail(n)[0], _tail(n)[2]) == (a, z)}
                issues.append("Numbers skipped between " + ", ".join(f"{names[x]} and {names[y]}" for x, y in gaps[:15]))
    return flags, issues


def built_shots(e):
    """The shots the confirmed rows describe, in edit order. A split shot is one shot with several parts."""
    out = {}
    for r in e["rows"]:
        if r["status"] != "confirmed":
            continue
        s = out.setdefault(r["number"], {"number": r["number"], "description": "", "requirement": "", "treatments": None, "given": None,
                                         "parts": [], "source": [], "by": r["by"], "time": r["time"]})
        s["parts"].append([r["start"], r["end"]])
        s["source"].append([r["source"]["reel"], *r["source"]["source"], r["source"]["speed"]] if r["source"] else None)
        for k in ("description", "requirement", "treatments", "given"):
            s[k] = s[k] or r[k]
    return list(out.values())


def _frames(s):
    measured = sum(b - a for a, b in s["parts"])
    given = s["given"]
    odd = len(s["parts"]) > 1 or any(x and x[3] is not None for x in s["source"])
    sure = given == measured and not odd
    basis = "given, matches the edit" if given == measured else "given, differs from the edit" if given else "measured from edit"
    return {"count": given or measured, "measured": measured, "given": given, "basis": basis,
            "confirmed": {"by": s["by"], "time": s["time"]} if sure else None}


def _moved(old, new):
    """Shots whose place among the others changed: everything outside the longest run that kept its order."""
    place = {n: i for i, n in enumerate(old)}
    common = [n for n in new if n in place]
    best = []
    for i, n in enumerate(common):
        run = max((best[j] for j in range(i) if place[common[j]] < place[n]), key=len, default=[])
        best.append(run + [n])
    keep = set(max(best, key=len, default=[]))
    return {n for n in common if n not in keep}


def compare(q, e):
    """What applying this edit would change, per shot number."""
    old, gone, new = {s["number"]: s for s in q["shots"]}, {s["number"] for s in q["omitted"]}, built_shots(e)
    moved = _moved(list(old), [s["number"] for s in new])
    out = {"added": [], "returned": [], "removed": [n for n in old if n not in {s["number"] for s in new}], "moved": [], "retimed": [],
           "redescribed": [], "unchanged": 0}
    for s in new:
        n = s["number"]
        if n not in old:
            out["returned" if n in gone else "added"].append(n)
            continue
        o, changed = old[n], False
        length = sum(b - a for a, b in s["parts"])
        both = s["source"] and o["source"] and all(s["source"]) and all(o["source"])
        if o["frames"]["measured"] != length or (s["given"] and s["given"] != o["frames"]["given"]) or (both and s["source"] != o["source"]):
            out["retimed"].append(n)
            changed = True
        if any(s[k] and s[k] != o[k] for k in ("description", "requirement", "treatments")):
            out["redescribed"].append(n)
            changed = True
        if n in moved:
            out["moved"].append(n)
            changed = True
        out["unchanged"] += not changed
    return out


# ------------------------------------------------------------------ views
def _shot_view(q, s):
    kinds = s["treatments"] if s["treatments"] is not None else q["treatments"]
    plate = next((p for p in reversed(s["plates"]) if p["status"] == "ready"), None)
    warn = []
    if plate:
        if plate["missing_count"]:
            warn.append(f"plate has {plate['missing_count']} missing frame(s)")
        if plate["count"] < s["frames"]["count"]:
            warn.append(f"plate has {plate['count']} frames, the shot needs {s['frames']['count']}")
    elif NEEDS_PLATE & set(kinds):
        warn.append("needs a plate without burned-in text")
    exists = bool(s["shot"] and C.versions(s["shot"]))
    if exists:
        c = C.shot_settings(s["shot"])
        n = c["frame_end"] - c["frame_start"] + 1
        if n != s["frames"]["count"]:
            warn.append(f"the shot is set to render {n} frames")
    return dict(s, exists=exists, warnings=warn, plate=plate)


def overview():
    film = read_film()
    reels = []
    for r in film["reels"]:
        rows = []
        for sid in r["sequences"]:
            try:
                q = read_sequence(sid)
            except (PVError, ValueError, OSError):
                rows.append({"id": sid, "name": "record cannot be read", "broken": True})
                continue
            e = _open_edit(q)
            rows.append({"id": sid, "name": q["name"], "treatments": q["treatments"], "shots": len(q["shots"]),
                         "unconfirmed": sum(not s["frames"]["confirmed"] for s in q["shots"]),
                         "to_review": sum(bool(s["pending"]) for s in q["shots"]), "omitted": len(q["omitted"]),
                         "intake": e and {"id": e["id"], "status": e["status"], "rows": len(e["rows"]), "left": sum(x["status"] == "draft" for x in e["rows"])}})
        reels.append(dict(r, sequences=rows))
    return {"reels": reels, "treatments": TREATMENTS}


def _open_edit(q):
    return next((e for e in q["edits"] if e["status"] in ("reading", "failed", "draft")), None)


def view(sid):
    q = read_sequence(sid)
    film = read_film()
    e = _open_edit(q)
    out = {k: q[k] for k in ("id", "name", "rev", "treatments", "active")}
    out["reel"] = next((r["id"] for r in film["reels"] if sid in r["sequences"]), None)
    out["reels"] = [{"id": r["id"], "name": r["name"]} for r in film["reels"]]
    out["kinds"] = TREATMENTS
    out["shots"], out["omitted"] = [_shot_view(q, s) for s in q["shots"]], [_shot_view(q, s) for s in q["omitted"]]
    out["edits"] = [{k: x.get(k) for k in ("id", "path", "status", "by", "time", "frames", "fps", "sha256")} for x in q["edits"]]
    out["history"] = q["events"][-30:][::-1]
    out["intake"] = None
    if e:
        flags, issues = row_flags(e)
        decided = e["status"] == "draft" and all(r["status"] != "draft" for r in e["rows"])
        out["intake"] = dict(e, rows=[dict(r, flags=flags[r["id"]]) for r in e["rows"]], issues=e.get("notes", []) + issues,
                             changes=compare(q, e) if decided else None)
    return out


# ------------------------------------------------------------------ actions
def act(d):
    """One change to the film. Returns what the server has to start, if anything."""
    name = d.get("action")
    fn = ACTIONS.get(name)
    if not fn:
        raise PVError("unknown action")
    with Film() as f:
        if name in FILM_ACTIONS:
            return fn(f, d) or {}
        if type(d.get("rev")) is not int:
            raise PVError("refresh the page and try again")
        return fn(f, f.sequence(d["id"], d["rev"]), d) or {}


def _reel(f, d):
    return _find(f.film["reels"], "id", d.get("reel"), "reel")


def reel_add(f, d):
    name = text(d, "name", 60, True)
    if any(r["name"].casefold() == name.casefold() for r in f.film["reels"]):
        raise PVError("there is already a reel with this name")
    f.film["reel_count"] += 1
    f.film["reels"].append({"id": f"R{f.film['reel_count']:02d}", "name": name, "sequences": []})


def reel_rename(f, d):
    name, r = text(d, "name", 60, True), _reel(f, d)
    if any(x is not r and x["name"].casefold() == name.casefold() for x in f.film["reels"]):
        raise PVError("there is already a reel with this name")
    r["name"] = name


def reel_move(f, d):
    _step(f.film["reels"], _reel(f, d), d.get("step"))


def reel_remove(f, d):
    r = _reel(f, d)
    if r["sequences"]:
        raise PVError("move the reel's sequences to another reel first")
    f.film["reels"].remove(r)


def sequence_add(f, d):
    sid, r = text(d, "id", 24, True), _reel(f, d)
    if not CODE.fullmatch(sid) or RESERVED.fullmatch(sid):
        raise PVError("sequence codes use letters, digits, - and _ (2-24 characters)")
    if os.path.exists(_path(sid)):
        raise PVError(f"{sid} already exists")
    f.open[sid] = {"schema": 1, "id": sid, "name": text(d, "name", 100), "rev": 0, "treatments": treatments(d.get("treatments", [])), "active": None,
                   "edits": [], "shots": [], "omitted": [], "shot_count": 0, "events": []}
    _log(f.open[sid], text(d, "by", 80), "sequence created")
    r["sequences"].append(sid)


def sequence_move(f, d):
    r = next((r for r in f.film["reels"] if d.get("id") in r["sequences"]), None)
    if not r:
        raise PVError("unknown sequence")
    _step(r["sequences"], d["id"], d.get("step"))


def sequence_settings(f, q, d):
    q["name"] = text(d, "name", 100)
    new = treatments(d.get("treatments"))
    r = _reel(f, d)
    by = who(d)
    if new != q["treatments"]:
        for s in q["shots"]:
            if s["treatments"] is None:
                _reopen(s, "treatment changed", by)
        q["treatments"] = new
    for x in f.film["reels"]:
        if q["id"] in x["sequences"] and x is not r:
            x["sequences"].remove(q["id"])
            r["sequences"].append(q["id"])
    _log(q, by, "sequence settings saved")


def _reopen(s, what, why):
    if not any(p["what"] == what for p in s["pending"]):
        s["pending"].append({"what": what, "from": why, "time": C.now()})


# -- intake
def edit_add(f, q, d):
    if _open_edit(q):
        raise PVError("finish or discard the edit that is being taken in first")
    path, by = _pick(d.get("path"), MOVIES, "movie (.mov, .mp4, .mxf, .avi, .mkv)"), who(d)
    eid = f"E{len(q['edits']) + 1:03d}"
    q["edits"].append({"id": eid, "path": path, "status": "reading", "error": "", "by": by, "time": C.now(), "notes": [], "rows": [], "list": [],
                       "list_file": None, "cuts": {"by": "picture"}, "frames": 0, "fps": "", "sha256": ""})
    _log(q, by, f"{eid}: rough edit registered, {os.path.basename(path)}")
    return {"job": (f"Read rough edit  {q['id']} {eid}", ["sequence-edit", q["id"], eid])}


def _draft(q, d, state="draft"):
    e = _find(q["edits"], "id", d.get("edit"), "edit")
    if e["status"] != state:
        raise PVError(f"{e['id']} is not open for changes")
    return e


def edit_retry(f, q, d):
    e = _find(q["edits"], "id", d.get("edit"), "edit")
    if e["status"] not in ("reading", "failed"):
        raise PVError("this edit has been read already")
    e["status"], e["error"] = "reading", ""
    return {"job": (f"Read rough edit  {q['id']} {e['id']}", ["sequence-edit", q["id"], e["id"]])}


def edit_discard(f, q, d):
    e = _find(q["edits"], "id", d.get("edit"), "edit")
    if e is not _open_edit(q):
        raise PVError("only an edit that is not in use can be discarded")
    e["status"] = "discarded"
    _log(q, who(d), f"{e['id']}: discarded")


def _undecided(e):
    if any(r["status"] != "draft" for r in e["rows"]):
        raise PVError("some rows are already decided. Reopen them first, or correct single cuts with split and join")


def cuts_picture(f, q, d):
    e = _draft(q, d)
    _undecided(e)
    t = float(d.get("threshold", THRESHOLD))
    if not 0.02 <= t <= 0.95:
        raise PVError("sensitivity must be between 0.02 and 0.95")
    with open(_path(q["id"], "edits", e["id"], "scores.json"), encoding="utf-8") as x:
        scores = json.load(x)
    spans = _suggest(scores, t)
    if len(spans) > 2000:
        raise PVError(f"this would make {len(spans)} cuts; use a higher value")
    _set_cuts(e, spans, "picture", {"threshold": t, "possible": _possible(scores, t)})


def cuts_edl(f, q, d):
    e = _draft(q, d)
    _undecided(e)
    path, raw = _small(d.get("path"), (".edl",), "edit list (.edl)")
    fps = Fraction(e["fps"])
    events, notes = parse_edl(raw.decode("utf-8", "replace"), fps)
    start = text(d, "start", 11)
    if start and not re.fullmatch(r"\d\d([:;.]\d\d){3}", start):
        raise PVError("the start timecode looks like 01:00:00:00")
    # The event times already carry the list's own drop-frame rule, so the typed time must use it as well.
    drop = any(x in raw.upper() for x in (b"FCM: DROP", b"FCM:DROP")) or ";" in start
    zero = timecode(start, fps, drop) if start else min(x["start"] for x in events)
    spans, at = {}, {0, e["frames"]}
    for x in sorted(events, key=lambda x: x["start"]):
        a, b = x["start"] - zero, x["end"] - zero
        if b <= 0 or a >= e["frames"]:
            notes.append(f"event {x['event']} is outside the movie")
            continue
        if a < 0 or b > e["frames"]:
            notes.append(f"event {x['event']} runs past the {'start' if a < 0 else 'end'} of the movie")
        a, b = max(0, a), min(e["frames"], b)
        if a in spans:
            notes.append(f"events {spans[a]['event']} and {x['event']} start on the same frame")
        spans[a] = x
        at |= {a, b}
    if not spans:
        raise PVError("no event of this edit list falls inside the movie. Check the start timecode")
    at = sorted(at)
    e["notes"] = [n for n in e["notes"] if not n.startswith("Edit list: ")] + ["Edit list: " + n for n in notes[:20]]
    _set_cuts(e, [{"start": a, "end": b, "source": {k: spans[a][k] for k in ("event", "reel", "clip", "source", "speed", "transition")} if a in spans else None}
                  for a, b in zip(at, at[1:])], "edl", {"file": path, "sha256": hashlib.sha256(raw).hexdigest(), "start": start})
    _log(q, who(d), f"{e['id']}: cuts from {os.path.basename(path)}")


def list_add(f, q, d):
    e = _draft(q, d)
    path, raw = _small(d.get("path"), (".csv", ".txt", ".tsv"), "shot list saved as CSV")
    e["list"], e["list_file"] = parse_list(raw), {"file": path, "sha256": hashlib.sha256(raw).hexdigest()}
    for r in e["rows"]:           # an earlier list's untouched suggestions go; what a person typed stays
        if r["status"] == "draft" and r["filled"]:
            r.update(number="", description="", requirement="", given=None, filled="")
    _fill(e)
    _log(q, who(d), f"{e['id']}: shot list {os.path.basename(path)}, {len(e['list'])} shots")


def _row(e, d):
    r = _find(e["rows"], "id", d.get("row"), "row")
    return r, e["rows"].index(r)


def cut_split(f, q, d):
    e = _draft(q, d)
    r, i = _row(e, d)
    at = d.get("frame")
    if type(at) is not int or not r["start"] < at < r["end"]:
        raise PVError("choose a frame after the first one of this cut")
    e["rows"][i:i + 1] = [dict(r, end=at, status="draft", by="", time=""), _new_row(e, at, r["end"])]


def cut_join(f, q, d):
    e = _draft(q, d)
    r, i = _row(e, d)
    if i + 1 == len(e["rows"]):
        raise PVError("there is no cut after this one")
    e["rows"][i:i + 2] = [dict(r, end=e["rows"][i + 1]["end"], status="draft", by="", time="")]


def row_save(f, q, d):
    e = _draft(q, d)
    r, _ = _row(e, d)
    decision = d.get("decision")
    if decision not in ("confirm", "skip", "draft"):
        raise PVError("choose confirm, not a VFX shot, or save as draft")
    by = who(d)
    if decision == "skip":
        r.update(status="skipped", by=by, time=C.now(), reason=text(d, "reason", 200))
        return
    number = text(d, "number", 60, decision == "confirm")
    new = {"number": number, "description": text(d, "description", 1000), "requirement": text(d, "requirement", 2000),
           "treatments": treatments(d.get("treatments"), True), "given": count_of(d.get("given"), "frame count"), "split": d.get("split") is True, "filled": ""}
    known = next((x for x in e["list"] if x["number"] == number), None)
    old = next((s for s in q["shots"] + q["omitted"] if s["number"] == number), None)
    if known:             # the list only fills what was left empty
        new["description"], new["requirement"] = new["description"] or known["description"], new["requirement"] or known["requirement"]
        new["given"] = new["given"] or known["frames"]
    elif old:
        new["description"], new["requirement"] = new["description"] or old["description"], new["requirement"] or old["requirement"]
    if decision == "confirm":
        same = [x for x in e["rows"] if x is not r and x["status"] == "confirmed" and x["number"] == number]
        if same and not (new["split"] and all(x["split"] for x in same)):
            raise PVError(f"{number} is already confirmed for another cut. If this is one shot split across cuts, tick that box on both; otherwise correct the number")
    r.update(new, status="confirmed" if decision == "confirm" else "draft", by=by if decision == "confirm" else "", time=C.now(), reason="")


def _taken(shot):
    good, bad = C.sequence_records()
    if bad:
        raise PVError("cannot read the sequence record " + ", ".join(bad) + ", so it is not certain that this shot is free")
    return next((q["id"] for q in good for s in q["shots"] + q["omitted"] if (s["shot"] or "").casefold() == shot.casefold()), None)


def _usable(name):
    return bool(CODE.fullmatch(name)) and not RESERVED.fullmatch(name)


def _new_shot(q, number, **more):
    q["shot_count"] += 1
    return dict({"uid": f"S{q['shot_count']:03d}", "number": number, "shot": None, "description": "", "description_rev": 1, "requirement": "",
                 "treatments": None, "parts": [], "source": [], "frames": None, "plates": [], "pending": [], "edit": None}, **more)


def edit_apply(f, q, d):
    e, by = _draft(q, d), who(d)
    left = sum(r["status"] == "draft" for r in e["rows"])
    if left:
        raise PVError(f"{left} row(s) still need a decision")
    new = built_shots(e)
    if not new:
        raise PVError("no row is confirmed as a VFX shot")
    c = compare(q, e)
    if d.get("changes") != c:
        raise PVError("the changes are different from the ones shown; check the list and try again")
    old = {s["number"]: s for s in q["shots"] + q["omitted"]}
    names = {(s["shot"] or "").casefold() for s in q["shots"] + q["omitted"]}
    shots = []
    for n in new:
        k = n["number"]
        s = old.pop(k, None)
        if not s:
            s = _new_shot(q, k)
            if _usable(k) and k.casefold() not in names and not os.path.exists(C.shot_dir(k)) and not _taken(k):
                s["shot"] = k          # planned under its own number; a shot that already exists is only linked by a person
                names.add(k.casefold())
        fresh = _frames(n)
        o = s["frames"]
        if not o or k in c["retimed"] or k in c["returned"]:
            s["frames"] = fresh
        for what, key in (("retimed", "retimed"), ("moved", "moved"), ("new description or treatment", "redescribed"), ("back in the edit", "returned")):
            if k in c[key]:
                _reopen(s, what, e["id"])
        if k in c["redescribed"] or k in c["returned"] or k in c["added"]:
            if n["description"] and n["description"] != s["description"]:
                s["description_rev"] += bool(s["description"])
            for x in ("description", "requirement", "treatments"):
                s[x] = n[x] or s[x]
        s.update(parts=n["parts"], source=n["source"], edit=e["id"])
        shots.append(s)
    q["shots"], q["omitted"] = shots, list(old.values())      # an omitted shot stays out of final rendering
    for x in q["edits"]:
        if x["status"] == "active":
            x["status"] = "replaced"
    e["status"], q["active"] = "active", e["id"]
    _log(q, by, f"{e['id']} is now the edit: " + ", ".join(f"{len(c[k])} {k}" for k in ("added", "returned", "removed", "moved", "retimed", "redescribed") if c[k]) + f"; {c['unchanged']} unchanged")


# -- shots
def _shot(q, d, all_=False):
    return _find(q["shots"] + (q["omitted"] if all_ else []), "uid", d.get("uid"), "shot")


def _exact(name):
    """The shot folder's own spelling, or None. Windows ignores case, the records do not."""
    root = C.rel(C.cfg()["paths"]["shots_root"])
    return next((n for n in (os.listdir(root) if os.path.isdir(root) else []) if n.casefold() == name.casefold() and C.versions(n)), None)


def shot_join(f, q, d):
    name = _exact(text(d, "shot", 24, True))
    by = who(d)
    if not name:
        raise PVError("choose an existing shot")
    other = _taken(name)
    if other:
        raise PVError(f"{name} is already in sequence {other}")
    if any(s["number"] == name for s in q["shots"] + q["omitted"]):
        raise PVError(f"this sequence already has a shot numbered {name}; link it there instead")
    c = C.shot_settings(name)
    n = c["frame_end"] - c["frame_start"] + 1
    q["shots"].append(_new_shot(q, name, shot=name, frames={"count": n, "measured": None, "given": None, "basis": "from the shot's settings",
                                                           "confirmed": {"by": by, "time": C.now()}}))
    _log(q, by, f"{name} joined")


def shot_link(f, q, d):
    s, by = _shot(q, d), who(d)
    name = text(d, "shot", 24)
    if s["shot"] and C.versions(s["shot"]):
        raise PVError(f"{s['number']} is already linked to {s['shot']}")
    if not _usable(name):
        raise PVError("shot names use letters, digits, - and _ (2-24 characters)")
    name = _exact(name) or name
    if name.casefold() != (s["shot"] or "").casefold() and _taken(name):
        raise PVError(f"{name} is already in sequence {_taken(name)}")
    s["shot"] = name
    _log(q, by, f"{s['number']} linked to {name}")


def shot_take_out(f, q, d):
    s, by, why = _shot(q, d, True), who(d), text(d, "reason", 200, True)
    for group in ("shots", "omitted"):
        if s in q[group]:
            q[group].remove(s)
    q.setdefault("taken_out", []).append(dict(s, taken_out={"by": by, "time": C.now(), "reason": why}))
    _log(q, by, f"{s['number']} taken out of the sequence: {why}")


def shot_move(f, q, d):
    if q["active"]:
        raise PVError("the order comes from the edit; take in a new edit to change it")
    _step(q["shots"], _shot(q, d), d.get("step"))


def shot_edit(f, q, d):
    s, by = _shot(q, d), who(d)
    new = {"description": text(d, "description", 1000), "requirement": text(d, "requirement", 2000), "treatments": treatments(d.get("treatments"), True)}
    if all(s[k] == v for k, v in new.items()):
        return
    s["description_rev"] += new["description"] != s["description"]
    s.update(new)
    _reopen(s, "new description or treatment", by)
    _log(q, by, f"{s['number']}: description or treatment changed")


def frames_confirm(f, q, d):
    s, by, n = _shot(q, d), who(d), count_of(d.get("count"), "frame count")
    if not n:
        raise PVError("enter the frame count")
    if n != s["frames"]["count"]:
        s["frames"]["basis"] = "entered by " + by
    s["frames"].update(count=n, confirmed={"by": by, "time": C.now()})
    _log(q, by, f"{s['number']}: {n} frames confirmed")


def shot_reviewed(f, q, d):
    s, by = _shot(q, d), who(d)
    seen = [p["what"] for p in s["pending"]]
    if not seen or d.get("seen") != seen:
        raise PVError("the open changes are different from the ones shown; refresh and check again")
    s["pending"] = []
    _log(q, by, f"{s['number']}: reviewed ({', '.join(seen)})")


def plate_add(f, q, d):
    s, by = _shot(q, d), who(d)
    path = _pick(d.get("path"), MOVIES + IMAGES, "movie or image frame")
    if d.get("clean") is not True:
        raise PVError("confirm that the plate has no burned-in text")
    if any(os.path.normcase(e["path"]) == os.path.normcase(path) for x in C.sequence_records()[0] for e in x["edits"]):
        raise PVError("this file is a rough edit with burned-in text, so it cannot be a plate")
    pid = f"PL{len(s['plates']) + 1:02d}"
    s["plates"].append({"id": pid, "path": path, "status": "reading", "error": "", "by": by, "time": C.now()})
    _log(q, by, f"{s['number']}: plate {pid} registered, {os.path.basename(path)}")
    return {"job": (f"Read plate  {q['id']} {s['number']}", ["sequence-plate", q["id"], s["uid"], pid])}


def plate_start(f, q, d):
    """Which plate frame is the shot's first. A plate usually has extra frames at both ends."""
    s, by = _shot(q, d), who(d)
    p = next((p for p in reversed(s["plates"]) if p["status"] == "ready"), None)
    if not p or p["id"] != d.get("plate"):
        raise PVError("the plate is not the one that was shown; load the page again")
    first, last = (1, p["count"]) if p["kind"] == "movie" else (p["first"], p["last"])
    frame = d.get("frame")
    if type(frame) is not int or not first <= frame <= last:
        raise PVError(f"the first frame must be a whole number from {first} to {last}")
    p["start"] = {"frame": frame, "by": by, "time": C.now(), "shot": [s["frames"]["count"], [b - a for a, b in s["parts"]]]}
    _log(q, by, f"{s['number']}: starts on plate frame {frame} of {p['id']}")


FILM_ACTIONS = {"reel_add", "reel_rename", "reel_move", "reel_remove", "sequence_add", "sequence_move"}
ACTIONS = {fn.__name__: fn for fn in (reel_add, reel_rename, reel_move, reel_remove, sequence_add, sequence_move, sequence_settings, edit_add, edit_retry,
                                      edit_discard, cuts_picture, cuts_edl, list_add, cut_split, cut_join, row_save, edit_apply, shot_join, shot_link,
                                      shot_take_out, shot_move, shot_edit, frames_confirm, shot_reviewed, plate_add, plate_start)}
