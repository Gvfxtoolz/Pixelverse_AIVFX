"""A record of every AI look and final render, kept whether it finished, failed or was stopped. It records only:
nothing is limited or refused here.

One file per attempt in <shot>/review/attempts, written before the work starts. While it runs, a second file is touched
every few seconds, so an attempt that was killed or lost with the computer still shows how long it ran."""
import json
import os
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pvcore as C
from pvcore import PVError

REASONS = {"first": "First round", "note": "Review note", "description": "Changed description", "check": "Failed check",
           "fault": "Technical fault", "other": "Other", "none": "Not given"}
ID = re.compile(r"\d{8}T\d{12}-[0-9a-f]{8}")
BEAT, LOST = 10, 60
CLOSED = "the app was closed while this job was active"
OPEN = ("queued", "running")
_current = None
_cache = {}


def _dir(shot):
    return os.path.join(C.shot_dir(shot), "review", "attempts")


def _file(shot, aid, ext=".json"):
    return os.path.join(_dir(shot), aid + ext)


def _write(rec):
    p = _file(rec["shot"], rec["id"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    os.replace(tmp, p)


def _load(shot, aid):
    with open(_file(shot, aid), encoding="utf-8") as f:
        return json.load(f)


def new_round():
    """Looks asked for with one click belong together."""
    return uuid4().hex[:8]


def plan(shot, kind, version, place, provider=None, reason=None, why=None, by=None, round_=None, settings=None):
    """Write the attempt down before anything is queued or started."""
    if (reason or "none") not in REASONS:
        raise PVError("choose a reason from the list: " + ", ".join(REASONS))
    q = C.sequence_info(shot)
    rec = {"schema": 1, "id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f-") + uuid4().hex[:8], "shot": shot, "version": version, "type": kind,
           "sequence": q["id"] if q else None, "number": q["number"] if q else None, "round": round_ or new_round(), "provider": provider, "place": place,
           "reason": reason or "none", "why": str(why or "").strip()[:300], "by": str(by or "").strip()[:80], "settings": settings or {},
           "asked": C.now(), "started": None, "ended": None, "status": "queued", "minutes": None, "result": None, "error": ""}
    _write(rec)
    return rec


def begun(rec):
    """From here on the attempt has cost something. A look that is refused before this was only asked for."""
    rec["begun"] = True


def _message(e):
    """ComfyUI answers with a page of data; the sentence inside it is what helps."""
    s = str(e) if isinstance(e, PVError) else f"{type(e).__name__}: {e}"
    said = re.search(r'"exception_message":\s*"((?:[^"\\]|\\.)+)"', s)
    if said:
        node = re.search(r'"node_type":\s*"([^"]+)"', s)
        s = "ComfyUI: " + json.loads(f'"{said.group(1)}"', strict=False).strip() + (f" ({node.group(1)})" if node else "")
    return s[:400]


def _beat(path, stop):
    while not stop.wait(BEAT):
        try:
            os.utime(path)
        except OSError:
            pass


@contextmanager
def running(shot, aid, **info):
    """The work itself. A final render that calls the EXR step stays one attempt."""
    global _current
    if _current:
        yield _current
        return
    if aid:
        if not ID.fullmatch(aid) or not os.path.isfile(_file(shot, aid)):
            raise PVError("unknown attempt")
        rec = _load(shot, aid)
        if rec["status"] != "queued":
            raise PVError(f"attempt {aid} has already been used")
    else:
        rec = plan(shot, **info)
    alive, stop, t0 = _file(shot, rec["id"], ".alive"), threading.Event(), time.time()
    with open(alive, "w", encoding="utf-8"):
        pass
    rec.update(status="running", started=C.now(), t0=t0)
    _write(rec)
    threading.Thread(target=_beat, args=(alive, stop), daemon=True).start()
    _current = rec
    try:
        yield rec
        rec["status"] = "done"
    except KeyboardInterrupt:
        rec["status"] = "cancelled"
        raise
    except BaseException as e:
        rec["status"] = "refused" if isinstance(e, PVError) and not rec.get("begun") else "failed"
        rec["error"] = _message(e)
        raise
    finally:
        _current = None
        stop.set()
        rec.update(ended=C.now(), minutes=None if rec["status"] == "refused" else round((time.time() - t0) / 60, 3))
        _write(rec)
        _drop(alive)


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def job_ended(job):
    """Called by the queue when a job is over. Closes the attempt if the job could not do that itself."""
    argv = job.get("argv") or []
    if "--attempt" not in argv or len(argv) < 2:
        return
    shot, aid = argv[1], argv[argv.index("--attempt") + 1]
    if not os.path.isfile(_file(shot, aid)):
        return
    rec = _load(shot, aid)
    if rec["status"] not in OPEN:
        return
    if rec["status"] == "running":
        alive = _file(shot, aid, ".alive")
        last = time.time() if job["status"] != "interrupted" else os.path.getmtime(alive) if os.path.exists(alive) else rec["t0"]
        if job["status"] == "interrupted" and time.time() - last < LOST:
            return                      # the app was closed, but the work goes on by itself
        rec["minutes"] = round(max(0, last - rec["t0"]) / 60, 3)
        rec["ended"] = datetime.fromtimestamp(last, timezone.utc).isoformat(timespec="seconds")
        _drop(alive)
    else:
        rec["ended"] = C.now()
    rec["status"] = "cancelled" if job["status"] == "cancelled" else "lost" if job["status"] == "interrupted" else "failed"
    rec["error"] = rec["error"] or {"failed": "the job stopped before it could say why; see its log", "lost": "the app was closed before this finished"}.get(rec["status"], "")
    _write(rec)


# ------------------------------------------------------------------ reading
def after_closing(jobs):
    """Jobs for the Queue. One that was active when the app was closed may have gone on by itself, so what became of it is
    read from its attempt each time and never stored."""
    out, seen = [], {}
    for j in jobs:
        argv = j.get("argv") or []
        if j["status"] == "interrupted" and "--attempt" in argv:
            shot, aid = argv[1], argv[argv.index("--attempt") + 1]
            if shot not in seen:
                seen[shot] = {r["id"]: r for r in of_shot(shot)}
            r = seen[shot].get(aid, {})
            said = {"done": f"but it finished by itself; result: {r.get('result')}",
                    "failed": f"and then failed by itself: {r.get('error')}",
                    "running": "but it may still be working by itself; its result appears when it is done"}.get(r.get("status"))
            if said and (r["status"] != "running" or j.get("note") == CLOSED + "; submit it again"):      # otherwise it is known to be gone
                j = {**j, "note": f"{CLOSED}, {said}"}
        out.append(j)
    return out


def of_shot(shot):
    """Oldest first. A running attempt without a recent sign of life is shown as lost."""
    root, out = _dir(shot), []
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not ID.fullmatch(n[:-5]) or not n.endswith(".json"):
            continue
        p = os.path.join(root, n)
        try:
            s = os.stat(p)
            key = (s.st_size, s.st_mtime_ns)
            if _cache.get(p, (None,))[0] != key:
                with open(p, encoding="utf-8") as f:
                    _cache[p] = (key, json.load(f))
            rec = dict(_cache[p][1])
        except (OSError, ValueError):
            out.append({"id": n[:-5], "shot": shot, "status": "unreadable", "type": "", "reason": "none", "why": "", "by": "", "minutes": None, "place": "",
                        "sequence": None, "round": n, "asked": "", "started": None, "error": "this record cannot be read", "result": None, "settings": {}, "provider": None})
            continue
        if rec["status"] == "running":
            alive = p[:-5] + ".alive"
            last = os.path.getmtime(alive) if os.path.exists(alive) else rec["t0"]
            if time.time() - last > LOST:
                rec.update(status="lost", minutes=round(max(0, last - rec["t0"]) / 60, 3), error="it stopped without a result, for example because the computer was switched off")
        rec.pop("t0", None)
        out.append(rec)
    return out


def _later(rows, unrecorded):
    """Attempts that started count. Marks every one after the shot's first round of looks. The first round is the first request that gave a look."""
    first = "" if unrecorded else next((r["round"] for r in rows if r["type"] == "look" and r["status"] == "done"), None)
    seen = first == ""
    for r in rows:
        r["later"] = seen and r["round"] != first and (r["minutes"] is not None or r["status"] in OPEN)
        seen = seen or r["round"] == first
    return rows


def totals(rows):
    done = [r for r in rows if r["status"] not in OPEN]
    ran = [r for r in done if r["minutes"] is not None]
    here = [r for r in ran if r["place"] in ("gpu", "render")]
    other = [r for r in ran if r not in here]
    return {"attempts": len(ran) + len(rows) - len(done), "status": dict(Counter(r["status"] for r in rows)), "later": sum(r["later"] for r in rows),
            "reasons": dict(Counter(r["reason"] for r in rows if r["later"])), "gpu_minutes": round(sum(r["minutes"] for r in here), 3),
            "wasted_minutes": round(sum(r["minutes"] for r in here if r["status"] != "done"), 3),
            "other_minutes": round(sum(r["minutes"] for r in other), 3),
            "other_wasted_minutes": round(sum(r["minutes"] for r in other if r["status"] != "done"), 3)}


def _shot_rows(shot):
    rows = of_shot(shot)
    recorded = {r["result"] for r in rows if r["result"]}
    old = [k for k in C.load_state(shot)["looks"] if k not in recorded] if os.path.exists(C.state_path(shot)) else []
    return _later(rows, len(old)), len(old)


def shot_view(shot):
    rows, old = _shot_rows(shot)
    return {"reasons": REASONS, "rows": rows[::-1][:200], "totals": totals(rows), "unrecorded": old}


def sequence_view(sid):
    """What was asked while each shot belonged to this sequence."""
    root, rows, shots = C.rel(C.cfg()["paths"]["shots_root"]), [], {}
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if os.path.isdir(_dir(n)):
            mine = [r for r in _shot_rows(n)[0] if r["sequence"] == sid]
            if mine:
                rows += mine
                shots[n] = totals(mine)
    return {"reasons": REASONS, "totals": totals(rows), "shots": shots}
