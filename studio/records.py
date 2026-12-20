"""Local production snapshots and Excel reports. Never replace the active DB."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

import pvcore as C
from studio import production

NAME = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{12}")
TABLES = ("project", "briefs", "activity", "shot_plans")


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:12]


def destination(workspace, category):
    base = Path(workspace).resolve()
    folder = base / "Production_Records" / category
    if folder.resolve() != folder:
        raise C.PVError("Production records must stay inside this workspace")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def validate(db):
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise C.PVError("Database integrity check failed")
    return {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in TABLES}


def snapshots(workspace):
    root = destination(workspace, "Backups")
    return sorted((p.stem for p in root.glob("*.sqlite3") if NAME.fullmatch(p.stem)
                   and p.is_file() and p.resolve() == p), reverse=True)


def backup(workspace):
    root = destination(workspace, "Backups")
    out = root / (stamp() + ".sqlite3")
    tmp = out.with_suffix(".partial")
    try:
        with closing(production.connect(workspace)) as src, closing(sqlite3.connect(tmp)) as target:
            src.backup(target)
            counts = validate(target)
        tmp.rename(out)
        return {"path": str(out), "counts": counts, "id": out.stem}
    finally:
        tmp.unlink(missing_ok=True)


def recover(workspace, key):
    if not isinstance(key, str) or not NAME.fullmatch(key) or key not in snapshots(workspace):
        raise C.PVError("Choose a local backup from the list")
    src = destination(workspace, "Backups") / (key + ".sqlite3")
    out = destination(workspace, "Recovered") / stamp() / ".pv" / "production.sqlite3"
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        counts = validate(db)
        out.parent.mkdir(parents=True, exist_ok=False)
        with closing(sqlite3.connect(out)) as dst:
            db.backup(dst)
            if validate(dst) != counts:
                raise C.PVError("Recovered record counts differ")
    return {"path": str(out), "counts": counts, "id": key}


def export(workspace, shots):
    try:
        import xlsxwriter
    except ImportError:
        raise C.PVError("Excel export needs XlsxWriter from requirements-app.txt")
    root = destination(workspace, "Reports")
    out = root / ("Production-" + stamp() + ".xlsx")
    tmp = out.with_suffix(".partial")
    try:
        with closing(production.connect(workspace)) as db, xlsxwriter.Workbook(str(tmp), {
                "constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
            db.execute("BEGIN")
            write_report(book, db, shots)
        tmp.rename(out)
    finally:
        tmp.unlink(missing_ok=True)
    return {"path": str(out)}


def write_report(book, db, shots):
    head = book.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#17465C",
                            "valign": "vcenter"})
    cell = book.add_format({"valign": "top", "text_wrap": True, "font_color": "#183443"})

    def sheet(title, headers, widths, rows):
        ws = book.add_worksheet(title)
        ws.set_tab_color("#157971")
        ws.freeze_panes(1, 1)
        ws.set_row(0, 26)
        ws.hide_gridlines(2)
        for col, width in enumerate(widths):
            ws.set_column(col, col, width)
            ws.write_string(0, col, headers[col], head)
        end = 0
        for end, row in enumerate(rows, 1):
            if end >= 1048576:
                raise C.PVError(f"{title} exceeds Excel's row limit")
            for col, value in enumerate(row):
                if isinstance(value, int):
                    ws.write_number(end, col, value, cell)
                else:
                    ws.write_string(end, col, str(value or ""), cell)
        if end:
            ws.autofilter(0, 0, end, len(headers)-1)

    project = db.execute("SELECT name,code FROM project").fetchone()
    if not project:
        raise C.PVError("Set up the project before exporting")
    latest = {r["shot"]: dict(r) for r in db.execute(
        "SELECT * FROM activity WHERE id IN (SELECT MAX(id) FROM activity GROUP BY shot)")}
    setup = db.execute("SELECT options FROM project_setups ORDER BY id DESC LIMIT 1").fetchone()
    options = json.loads(setup[0]) if setup else {}
    sheet("Overview", ["Project", "Value"], [30, 62], [
        ("Name", project["name"]), ("Code", project["code"]), ("Generated", C.now()),
        ("Shots", len(shots)), ("Unassigned", sum(s["shot"] not in latest for s in shots)),
        ("Released for final", sum(bool(s["released"]) for s in shots)),
        ("Artist updates", db.execute("SELECT count(*) FROM activity").fetchone()[0]),
        ("Client", options.get("client")), ("Supervisor", options.get("supervisor")),
        ("Folder template", options.get("template")),
        ("Scope", "Shot status at export. Plan tasks include historical revisions.")])

    def shot_rows():
        for s in shots:
            a = latest.get(s["shot"], {})
            yield (s["shot"], s["latest"], a.get("sequence"), a.get("artist"), a.get("task"),
                   a.get("due"), s["scene"], s["look"], s["open_notes"], "Yes" if s["released"] else "No")
    sheet("Shots", ["Shot", "Revision", "Sequence", "Artist", "Task", "Due", "Scene", "Look",
                    "Open notes", "Released"], [20,12,16,22,36,16,20,20,14,13], shot_rows())
    sheet("Artist log", ["Entry", "Recorded", "Shot", "Revision", "Sequence", "Artist", "Task", "Due", "Note"],
          [10,30,20,12,16,24,32,16,72], db.execute(
              "SELECT id,recorded,shot,version,sequence,artist,task,due,note FROM activity ORDER BY id DESC"))
    sheet("Briefs", ["Brief", "Recorded", "Route", "Preference", "Creative brief"], [12,30,18,18,90],
          db.execute("SELECT id,recorded,route,budget,body FROM briefs ORDER BY id DESC"))

    def task_rows():
        for row in db.execute("SELECT * FROM shot_plans ORDER BY id DESC"):
            for t in json.loads(row["tasks"]):
                yield (row["id"], row["brief_id"], row["recorded"], row["shot"], row["version"],
                       row["artist"], row["protected"], t["label"], "Done" if t["done"] else "Open")
    sheet("Plan history", ["Plan", "Brief", "Recorded", "Shot", "Revision", "Artist", "Protected elements",
                           "Task", "Status"], [10,10,30,18,12,20,55,54,14], task_rows())
