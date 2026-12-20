import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from studio.library import Library
from studio import production
from pvcore import PVError


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.ws = self.base / "project"
        self.lib = Library(self.ws)
        self.refs = {k: self.base / k for k in ("bridge", "stock", "drive")}
        for root in self.refs.values():
            root.mkdir()
        (self.lib.storage / "libraries.json").write_text(json.dumps(self.refs, default=str))

    def test_folder_per_asset(self):
        folder = self.refs["bridge"] / "Downloaded" / "3d" / "Stone"
        folder.mkdir(parents=True)
        for file in ("rock_LOD0.fbx", "rock_LOD1.FBX", "rock_Preview.png"):
            (folder / file).write_bytes(b"placeholder")
        self.lib.scan("bridge", False)
        page = self.lib.page(query="stone")
        self.assertEqual(page["total"], 1)
        row = page["items"][0]
        self.assertEqual(row["path"], str(folder))
        self.assertEqual(self.lib.lookup(row["id"], "bridge").name, "rock_Preview.png")
        self.assertEqual(self.lib.page(query="missing")["total"], 0)
        self.assertEqual(self.lib.page(offset=24)["items"], [])
        with self.assertRaises(PVError):
            self.lib.lookup(row["id"], "stock")
        with patch.object(self.lib, "walk", side_effect=PermissionError("blocked")):
            self.lib.scan("bridge", False)
        self.assertEqual(self.lib.page()["total"], 1)

    def test_no_drive_index_or_arbitrary_paths(self):
        for key in ("drive", "../stock", "unknown"):
            with self.assertRaises(PVError):
                self.lib.scan(key, False)
        with self.assertRaises(PVError):
            self.lib.proxy("../private")
        self.assertFalse(list(self.refs["drive"].iterdir()))

    def test_cached_proxy_and_changed_source(self):
        clip = self.refs["stock"] / "Smoke Test.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=960x540:r=24", "-t", "1", str(clip)], check=True)
        original = clip.read_bytes()
        self.lib.scan("stock", False)
        uid = self.lib.page("stock")["items"][0]["id"]
        with patch("studio.library.C.ffmpeg", return_value="ffmpeg"):
            movie = self.lib.proxy(uid)
            self.assertEqual(movie, self.lib.proxy(uid))
        self.assertEqual(clip.read_bytes(), original)
        self.assertTrue(movie.is_relative_to(self.lib.storage))
        info = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
            "stream=codec_name,width,height", "-of", "json", str(movie)])
        self.assertEqual(json.loads(info)["streams"], [{"codec_name":"h264","width":640,"height":360}])
        clip.write_bytes(b"changed")
        with self.assertRaises(PVError):
            self.lib.proxy(uid)

    def test_local_briefs(self):
        data = dict(action="brief", body="Keep sign", route="Hybrid", budget="Offline")
        production.save(self.ws, data, [])
        self.assertEqual(production.briefs(self.ws)[0]["body"], "Keep sign")
        for key, value in [("budget","xx"), ("route","xx"), ("body"," ")]:
            with self.assertRaises(PVError):
                production.save(self.ws, {**data, key:value}, [])
        self.assertEqual(len(production.briefs(self.ws)), 1)

    def test_relink_keeps_other_sources(self):
        self.lib.link("stock", str(self.base))
        self.assertEqual(self.lib.roots(), {**self.refs, "stock": self.base})
        with self.assertRaises(PVError):
            self.lib.link("drive", str(self.base))
