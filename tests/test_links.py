from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import Bridge
from pvcore import PVError
from studio import connectors as K


class ExistingToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.ffmpeg = self.program("ffmpeg")
        self.python = self.program("python")

    def program(self, name):
        path = self.folder / (name + (".exe" if K.WIN else ""))
        path.touch()
        return str(path)

    def test_cancel_or_wrong_selection_runs_nothing(self):
        bridge = Bridge("local", None)
        with patch.object(bridge, "pick_file", return_value=None), patch.object(K, "_run") as run:
            self.assertIsNone(bridge.link_tool("python"))
            with self.assertRaises(PVError):
                bridge.link_tool("unknown")
            with self.assertRaises(PVError):
                K.link_existing_tool("python", self.ffmpeg)
            with self.assertRaises(PVError):
                K.link_existing_tool("ffmpeg", self.ffmpeg)
            run.assert_not_called()

    def test_missing_python_packages_keeps_old_config(self):
        with patch.object(K, "_run", return_value=(0, "(3, 11)")), patch.object(
                K, "check_python_env", return_value={"ok": False, "advice": "missing PIL"}), patch.object(K, "set_toml") as save:
            with self.assertRaisesRegex(PVError, "missing PIL"):
                K.link_existing_tool("python", self.python)
            save.assert_not_called()

    def test_no_fallback_to_other_ffmpeg(self):
        self.program("ffprobe")
        with patch.object(K, "_run", return_value=(0, "")), patch.object(K.C, "ffmpeg", return_value="other"), patch.object(K, "set_toml") as save:
            with self.assertRaisesRegex(PVError, "drawtext"):
                K.link_existing_tool("ffmpeg", self.ffmpeg)
            save.assert_not_called()
