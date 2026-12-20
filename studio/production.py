"""One production per workspace. Shot files remain authoritative for review."""
import datetime
import json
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
        CREATE TABLE IF NOT EXISTS project_setups (
            id INTEGER PRIMARY KEY, recorded TEXT NOT NULL, name TEXT NOT NULL,
            code TEXT NOT NULL, options TEXT NOT NULL, folders TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS briefs (
            id INTEGER PRIMARY KEY, recorded TEXT NOT NULL, body TEXT NOT NULL,
            route TEXT NOT NULL, budget TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS shot_plans (
            id INTEGER PRIMARY KEY, recorded TEXT NOT NULL, brief_id INTEGER NOT NULL,
            shot TEXT NOT NULL, version TEXT NOT NULL, protected TEXT NOT NULL,
            tasks TEXT NOT NULL, artist TEXT NOT NULL, FOREIGN KEY(brief_id) REFERENCES briefs(id));
        CREATE INDEX IF NOT EXISTS plans_by_shot ON shot_plans(shot,version,id);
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
        if data.get("action") not in ("log", "plan") or not db.execute("SELECT id FROM project").fetchone():
            raise C.PVError("Set up the project first")
        shot = field(data, "shot", 24)
        version = field(data, "version", 32)
        if not any(s["shot"] == shot and s["latest"] == version for s in shots):
            raise C.PVError("Shot or revision changed. Refresh the production board.")
        if data["action"] == "plan":
            save_plan(db, data, shot, version)
            return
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


def save_plan(db, data, shot, version):
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 40:
        raise C.PVError("Enter between 1 and 40 tasks")
    clean = []
    for task in tasks:
        if not isinstance(task, dict) or type(task.get("done")) is not bool:
            raise C.PVError("Each task needs a label and a completion flag")
        clean.append(dict(label=field(task, "label", 180), done=task["done"]))
    brief = data.get("brief_id")
    if type(brief) is not int or not db.execute("SELECT 1 FROM briefs WHERE id=?", (brief,)).fetchone():
        raise C.PVError("Choose a saved brief")
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("SELECT max(id) FROM shot_plans WHERE shot=? AND version=?", (shot, version)).fetchone()[0]
    if current != data.get("previous"):
        raise C.PVError("Plan updated elsewhere. Reopen it before saving.")
    db.execute("""INSERT INTO shot_plans(recorded,brief_id,shot,version,protected,tasks,artist)
                 VALUES(?,?,?,?,?,?,?)""", (C.now(), brief, shot, version, field(data, "protected", 1200),
                 json.dumps(clean), field(data, "artist", 80)))


def plans(workspace, shot):
    with closing(connect(workspace)) as db:
        rows = db.execute("""SELECT p.*, b.body, b.route, b.budget FROM shot_plans p
            JOIN briefs b ON b.id=p.brief_id WHERE p.shot=? ORDER BY p.id DESC""", (shot,))
        return [dict(r, tasks=json.loads(r["tasks"])) for r in rows]
