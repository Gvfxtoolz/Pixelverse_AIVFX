"""One production per workspace. Shot files remain authoritative for review."""
import datetime
import sqlite3
from contextlib import closing
from pathlib import Path

import pvcore as C


def connect(workspace):
    root = Path(workspace) / ".pv"
    root.mkdir(exist_ok=True)
    db = sqlite3.connect(root / "production.sqlite3")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS briefs (
            id INTEGER PRIMARY KEY, recorded TEXT NOT NULL, body TEXT NOT NULL,
            route TEXT NOT NULL, budget TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS project (
            id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, code TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY, recorded TEXT NOT NULL, shot TEXT NOT NULL,
            version TEXT NOT NULL, sequence TEXT NOT NULL, artist TEXT NOT NULL,
            task TEXT NOT NULL, due TEXT NOT NULL, note TEXT NOT NULL);
    """)
    return db


def field(data, key, limit, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise C.PVError(f"Check {key} (maximum {limit} characters)")
    return value.strip()


def save(workspace, data, shots):
    with closing(connect(workspace)) as db, db:
        if data.get("action") == "brief":
            route, budget = field(data, "route", 32), field(data, "budget", 24)
            if route not in ("Live action", "3D render", "Hybrid") or budget not in ("Offline", "Economy", "Balanced", "Quality"):
                raise C.PVError("Choose a supported workflow and budget")
            db.execute("INSERT INTO briefs(recorded,body,route,budget) VALUES(?,?,?,?)",
                       (C.now(), field(data, "body", 5000), route, budget))
            return
        if data.get("action") == "project":
            db.execute("INSERT OR REPLACE INTO project VALUES(1,?,?)",
                       (field(data, "name", 100), field(data, "code", 24)))
            return
        if data.get("action") != "log" or not db.execute("SELECT id FROM project").fetchone():
            raise C.PVError("Set up the project first")
        shot = field(data, "shot", 24)
        version = field(data, "version", 32)
        if not any(s["shot"] == shot and s["latest"] == version for s in shots):
            raise C.PVError("Shot or revision changed. Refresh the production board.")
        due = field(data, "due", 10, False)
        if due:
            due = datetime.date.fromisoformat(due).isoformat()
        db.execute("""INSERT INTO activity(recorded,shot,version,sequence,artist,task,due,note)
                      VALUES(?,?,?,?,?,?,?,?)""",
                   (C.now(), shot, version, field(data, "sequence", 32),
                    field(data, "artist", 80), field(data, "task", 100),
                    due, field(data, "note", 1000, False)))


def board(workspace, shots):
    with closing(connect(workspace)) as db:
        project = db.execute("SELECT name, code FROM project").fetchone()
        latest = {r["shot"]: dict(r) for r in db.execute(
            "SELECT * FROM activity WHERE id IN (SELECT MAX(id) FROM activity GROUP BY shot)")}
        history = db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 100")
        return {"project": dict(project) if project else None,
                "shots": [dict(s, assignment=latest.get(s["shot"])) for s in shots],
                "history": [dict(r) for r in history]}


def briefs(workspace):
    with closing(connect(workspace)) as db:
        return [dict(r) for r in db.execute("SELECT * FROM briefs ORDER BY id DESC LIMIT 30")]
