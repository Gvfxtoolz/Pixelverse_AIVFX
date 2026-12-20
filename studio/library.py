"""Read-only source catalog. Only the local workspace receives cache files."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import threading
from contextlib import closing
from uuid import uuid4

import pvcore as C

MOVIES = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".mxf", ".m4v"}
ROOTS = ("bridge", "stock", "drive")
PAGE = 24


def regular(path):
    try:
        st = path.lstat()
        return not (stat.S_ISLNK(st.st_mode) or
                    getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


class Library:
    def __init__(self, workspace):
        self.storage = Path(workspace).resolve() / ".pv"
        self.storage.mkdir(parents=True, exist_ok=True)
        self.busy = threading.Lock()
        self.proxy_lock = threading.Lock()
        self.status = {"busy": False, "message": ""}
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS assets(
                id TEXT PRIMARY KEY, source TEXT, relative TEXT, category TEXT,
                name TEXT, preview TEXT, stamp TEXT, root TEXT)""")

    def connect(self):
        db = sqlite3.connect(self.storage / "catalog.sqlite3", timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def roots(self):
        config = self.storage / "libraries.json"
        paths = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
        return {k: Path(paths[k]) for k in ROOTS if paths.get(k) and Path(paths[k]).is_absolute()}

    def link(self, source, folder):
        path = Path(folder)
        if source not in ("bridge", "stock") or not path.is_absolute() or not path.is_dir():
            raise C.PVError("Choose an existing asset folder")
        if not self.busy.acquire(False):
            raise C.PVError("Wait for the current scan to finish")
        try:
            roots = self.roots()
            roots[source] = path
            tmp = self.storage / (uuid4().hex + ".json")
            tmp.write_text(json.dumps(roots, default=str, indent=2), encoding="utf-8")
            tmp.replace(self.storage / "libraries.json")
            self.status = {"busy": False, "message": "Folder linked. Refresh to index it."}
        finally:
            self.busy.release()

    def scan(self, source, background=True):
        root = self.roots().get(source)
        if source not in ("bridge", "stock") or not root or not root.is_dir():
            raise C.PVError("Link an available local library first")
        if not self.busy.acquire(False):
            raise C.PVError("A scan is already running")
        self.status = {"busy": True, "message": "Reading folder names…"}

        def build():
            count = 0
            try:
                with closing(self.connect()) as db, db:
                    db.execute("CREATE TEMP TABLE pending AS SELECT * FROM assets WHERE 0")
                    for row in self.walk(root, source):
                        db.execute("INSERT INTO pending VALUES(?,?,?,?,?,?,?,?)", row)
                        count += 1
                        if count % 250 == 0:
                            self.status = {"busy": True, "message": f"Found {count:,} items…"}
                    db.execute("DELETE FROM assets WHERE source=?", (source,))
                    db.execute("INSERT INTO assets SELECT * FROM pending")
                message = f"Indexed {count:,} items from {source}."
            except Exception as exc:
                message = f"Index unchanged. {exc}"
            finally:
                self.status = {"busy": False, "message": message}
                self.busy.release()
        if background:
            threading.Thread(target=build, daemon=True).start()
        else:
            build()

    def walk(self, root, source):
        def failed(err):
            raise err

        for directory, dirs, files in os.walk(root, onerror=failed):
            folder = Path(directory)
            dirs[:] = [d for d in dirs if not d.startswith(".") and regular(folder / d)]
            if source == "bridge":
                if folder == root:
                    dirs[:] = [d for d in dirs if d.lower() not in {"temp", "support"}]
                if not any(f.lower().endswith(".fbx") for f in files):
                    continue
                preview = next((f for f in files if f.lower().endswith(
                    ("_preview.png", "_preview.jpg", "_preview.jpeg"))), "")
                items = [(folder, preview)]
            else:
                items = [(folder / f, "") for f in files if Path(f).suffix.lower() in MOVIES]
            for item, preview in items:
                if not regular(item):
                    continue
                rel = item.relative_to(root)
                info = item.stat()
                stamp = f"{info.st_size}-{info.st_mtime_ns}"
                uid = hashlib.sha256(f"{source}/{item}/{stamp}".encode()).hexdigest()
                yield (uid, source, rel.as_posix(), rel.parent.name, item.name,
                       preview, stamp, str(root))

    def page(self, source="bridge", query="", offset=0):
        if source not in ("bridge", "stock") or offset < 0 or offset > 10**9:
            raise C.PVError("Invalid page")
        roots = self.roots()
        root = roots.get(source)
        where = " FROM assets WHERE source=? AND root=? AND instr(lower(relative), lower(?)) > 0"
        args = (source, str(root), query[:160])
        with closing(self.connect()) as db:
            total = db.execute("SELECT count(*)" + where, args).fetchone()[0]
            rows = db.execute("SELECT id, name, relative, category, preview" + where +
                              " ORDER BY relative COLLATE NOCASE LIMIT ? OFFSET ?", (*args, PAGE, offset))
            items = [dict(r, path=str(root / r["relative"])) for r in rows]
        return dict(roots={k: str(p) for k, p in roots.items()}, source=source, items=items,
                    available=bool(root and root.is_dir()), total=total, offset=offset,
                    pageSize=PAGE, **self.status)

    def lookup(self, uid, source):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM assets WHERE id=? AND source=?", (uid, source)).fetchone()
        root = self.roots().get(source)
        if not row or not root or str(root) != row["root"]:
            raise C.PVError("Refresh the library index")
        path = root / row["relative"]
        if source == "bridge":
            if not row["preview"] or not row["preview"].lower().endswith((".png", ".jpg", ".jpeg")):
                raise C.PVError("No preview")
            path /= row["preview"]
        elif path.suffix.lower() not in MOVIES:
            raise C.PVError("Unsupported clip")
        if not regular(path) or not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
            raise C.PVError("Source offline or moved")
        info = path.stat()
        if source == "stock" and row["stamp"] != f"{info.st_size}-{info.st_mtime_ns}":
            raise C.PVError("Clip changed. Refresh the index.")
        return path

    def proxy(self, uid):
        path = self.lookup(uid, "stock")
        cache = self.storage / "proxies"
        cache.mkdir(exist_ok=True)
        dest = cache / (uid + ".mp4")
        if dest.is_file():
            return dest
        if not self.proxy_lock.acquire(False):
            raise C.PVError("Another preview is being prepared")
        tmp = cache / (uuid4().hex + ".mp4")
        try:
            result = subprocess.run([C.ffmpeg(), "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                "-format_whitelist", "mov,avi,matroska,webm,mxf", "-i", str(path), "-an", "-t", "10",
                "-vf", "fps=24,scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-pix_fmt", "yuv420p", "-c:v", "libx264", "-threads", "2", "-crf", "24",
                "-movflags", "+faststart", str(tmp)], capture_output=True, timeout=90,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode or not tmp.exists() or not tmp.stat().st_size:
                raise C.PVError("Cannot decode this clip. Check FFmpeg and source format.")
            tmp.replace(dest)
            return dest
        finally:
            tmp.unlink(missing_ok=True)
            self.proxy_lock.release()
