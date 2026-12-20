import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from tools.comfy_client import Comfy, ComfyError


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client = Comfy()
        self.client._req = Mock(return_value=b"frame")

    def fetch(self, folder, name="f.png"):
        image = {"subfolder": folder, "filename": name}
        return self.client.download({"outputs": {"1": {"images": [image]}}}, self.tmp.name)

    def test_windows_output(self):
        folder = r"pv\shot/v001_frames"
        path, = self.fetch(folder)
        self.assertEqual(Path(path), Path(self.tmp.name) / "pv_shot_v001_frames_f.png")
        url = self.client._req.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(url).query)["subfolder"], [folder])
        with self.assertRaises(FileExistsError):
            self.fetch("pv/shot/v001_frames")
        self.assertEqual(Path(path).read_bytes(), b"frame")

    def test_invalid_paths(self):
        for folder, name in [(r"..\out", "f.png"), ("", "../x"), ("C:/abs", "x"),
                             ("/abs", "x"), ("", r"x\f"), ("", "NUL.png"), ("", "x:stream")]:
            with self.subTest(folder=folder, name=name), self.assertRaises(ComfyError):
                self.fetch(folder, name)
        self.client._req.assert_not_called()
