"""Project setup for the current workspace. Paths come only from this catalog."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import stat

import pvcore as C
from studio import production

GROUPS = {
    "management": ("Production", ["00_Production/Schedules", "00_Production/Client_Notes"]),
    "editorial": ("Editorial", ["01_Editorial/Offline", "01_Editorial/Timelines", "01_Editorial/Audio"]),
    "plates": ("Live action", ["02_Source/Original_Plates", "02_Source/Camera_Data", "02_Source/Clean_Plates"]),
    "assets": ("3D assets", ["03_Assets/Characters", "03_Assets/Environments", "03_Assets/Props", "03_Assets/Published"]),
    "references": ("Look development", ["05_AI/References", "05_AI/Workflows", "05_AI/Approved_Looks"]),
    "review": ("Review", ["06_Review/Internal", "06_Review/Client"]),
    "delivery": ("Delivery", ["07_Deliveries/WIP", "07_Deliveries/Final", "07_Deliveries/Manifests"]),
    "archive": ("Archive", ["09_Archive"]),
}
PRESETS = {
    "Feature film": list(GROUPS),
    "Commercial": ["management", "editorial", "plates", "references", "review", "delivery"],
    "Personal": ["assets", "references", "review"],
    "Existing structure": [],
}


def current(db):
    project = db.execute("SELECT name,code FROM project").fetchone()
    row = db.execute("SELECT * FROM project_setups ORDER BY id DESC LIMIT 1").fetchone()
    return dict(project=dict(project) if project else None, revision=row["id"] if row else 0,
                options=json.loads(row["options"]) if row else None)


def settings(workspace):
    with closing(production.connect(workspace)) as db:
        return dict(current(db), workspace=str(Path(workspace).resolve()), presets=PRESETS,
                    groups={k: v[0] for k, v in GROUPS.items()})


def inspect_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "create"
    except OSError:
        return "blocked"
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return "blocked"
    return "keep"


def preview(workspace, data, state):
    if data.get("revision") != state["revision"] or data.get("prior") != state["project"]:
        raise C.PVError("Project changed in another window. Reopen setup.")
    name = production.field(data, "name", 100)
    code = production.field(data, "code", 24)
    groups = data.get("groups")
    if not isinstance(groups, list) or len(groups) > len(GROUPS) or any(
            not isinstance(g, str) or g not in GROUPS for g in groups):
        raise C.PVError("Unknown folder group")
    selected = [key for key in GROUPS if key in groups]
    template = next((key for key, value in PRESETS.items() if selected == value), "Custom")
    options = dict(groups=selected, template=template, client=production.field(data, "client", 100, False),
                   supervisor=production.field(data, "supervisor", 80, False))
    root = Path(workspace).resolve(strict=True)
    rows = {}
    for group in selected:
        for rel in GROUPS[group][1]:
            path = root
            blocked = False
            for part in rel.split("/"):
                path /= part
                label = path.relative_to(root).as_posix()
                if label not in rows:
                    rows[label] = "blocked" if blocked else inspect_path(path)
                blocked = rows[label] == "blocked"
    plan = dict(workspace=str(root), name=name, code=code, options=options,
                folders=rows, revision=state["revision"])
    plan["signature"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def configure(workspace, data):
    with closing(production.connect(workspace)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        plan = preview(workspace, data, current(db))
        if data.get("action") == "preview":
            return plan
        if data.get("action") != "apply" or data.get("signature") != plan["signature"]:
            raise C.PVError("Folder layout or project details changed. Preview again.")
        if "blocked" in plan["folders"].values():
            raise C.PVError("Resolve the blocked folders or deselect their groups.")
        root = Path(plan["workspace"])
        for relative, action in plan["folders"].items():
            path = root / relative
            if inspect_path(path.parent) != "keep" or path.resolve() != path or inspect_path(path) != action:
                raise C.PVError("Folder changed. Existing folders are untouched. Preview again.")
            if action == "create":
                try:
                    path.mkdir()
                except OSError as exc:
                    raise C.PVError(f"Could not create {relative}. Earlier folders remain. Preview again.") from exc
        db.execute("INSERT OR REPLACE INTO project VALUES(1,?,?)", (plan["name"], plan["code"]))
        db.execute("""INSERT INTO project_setups(recorded,name,code,options,folders) VALUES(?,?,?,?,?)""",
                   (C.now(), plan["name"], plan["code"], json.dumps(plan["options"]), json.dumps(plan["folders"])))
        return {"created": list(plan["folders"].values()).count("create"), **current(db)}
