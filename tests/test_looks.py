"""Reference stills and approvals over open notes. ComfyUI is replaced by a stand-in; no model runs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "comfy"), str(ROOT / "tools")]
import comfy_client  # noqa: E402
import pv  # noqa: E402
import pvcore as C  # noqa: E402
from pvcore import PVError  # noqa: E402
from studio import providers as P  # noqa: E402
from studio import server as SV  # noqa: E402

CUSTOM = {"type": "comfy_custom", "name": "Custom", "workflow": {}, "map": {"guide_video": {"node": "1", "input": "v"}}}
CLOUD = {"type": "cloud_http", "name": "Cloud", "submit": {}}


class FakeComfy:
    """Records what would be sent and returns two generated frames."""
    uploads, graphs = [], []

    def __init__(self, url):
        pass

    def alive(self):
        return True

    def upload(self, path, sub):
        self.uploads.append((os.path.basename(path), Path(path).read_bytes()))
        return sub + "/" + os.path.basename(path)

    def missing_models(self, graph):
        return []

    def queue(self, graph):
        self.graphs.append(graph)
        return "job"

    def wait(self, pid, on_tick=None):
        return {}

    def download(self, entry, out):
        os.makedirs(out)
        subprocess.run([C.ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=24",
                        "-frames:v", "2", os.path.join(out, "%04d.png")], check=True)
        return [os.path.join(out, n) for n in sorted(os.listdir(out))]


class LookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        shutil.copy(ROOT / "pixelverse.toml", self.ws)
        before = dict(C._cfg)
        self.addCleanup(lambda: (C._cfg.clear(), C._cfg.update(before)))
        C.load_config(str(self.ws / "pixelverse.toml"))
        self.still = self.ws / "Approved lab.PNG"
        self.still.write_bytes(b"first still")
        FakeComfy.uploads, FakeComfy.graphs = [], []

    # ---------------------------------------------------------------- the app's variants button
    def app(self):
        jobs = []
        app = SV.App.__new__(SV.App)
        app.shot, app.ver = lambda s: s, lambda s, v: v or "v001"
        app.jobs = SimpleNamespace(submit_pv=lambda title, args, shot, after=None: jobs.append(args) or str(len(jobs)))
        return app, jobs

    def test_variants_pass_the_reference_to_every_job(self):
        app, jobs = self.app()
        app.action_variants({"shot": "T1", "ref": str(self.still), "variants": [{"seed": 1}, {"seed": 2}]})
        self.assertEqual([a[a.index("--ref") + 1] for a in jobs], [str(self.still)] * 2)

    def test_no_reference_adds_no_argument(self):
        app, jobs = self.app()
        app.action_variants({"shot": "T1", "ref": "", "variants": [{"seed": 1}]})
        self.assertNotIn("--ref", jobs[0])

    def test_unusable_reference_queues_nothing(self):
        app, jobs = self.app()
        text = self.ws / "notes.txt"
        text.write_text("x")
        for ref in (str(self.ws / "gone.png"), str(text), ["x"]):
            with self.assertRaises(PVError):
                app.action_variants({"shot": "T1", "ref": ref, "variants": [{"seed": 1}]})
        # the second variant's provider cannot use a still, so the first must not start either
        with mock.patch.object(P, "load_providers", return_value={**P.BUILTIN, "cloud": CLOUD}):
            with self.assertRaisesRegex(PVError, "no reference still input"):
                app.action_variants({"shot": "T1", "ref": str(self.still), "variants": [{"seed": 1}, {"provider": "cloud"}]})
        self.assertEqual(jobs, [])

    def test_custom_workflow_needs_a_mapped_reference(self):
        with self.assertRaisesRegex(PVError, "no reference still input"):
            P.check_reference("custom", CUSTOM, str(self.still))
        mapped = {**CUSTOM, "map": {**CUSTOM["map"], "reference_image": {"node": "2", "input": "image"}}}
        self.assertEqual(P.check_reference("custom", mapped, str(self.still)), str(self.still))

    # ---------------------------------------------------------------- what is stored with the look
    def look(self, ref):
        guides = Path(C.ver_dir("T1", "v001")) / "guides_preview"
        guides.mkdir(parents=True, exist_ok=True)
        (guides / "guides.json").write_text(json.dumps({"frames_in": 2}))
        for name in ("guide_depth.mp4", "guide_mask.mp4"):
            (guides / name).write_bytes(b"guide")
        args = SimpleNamespace(shot="T1", version="v001", provider=None, ref=ref, prompt="lab", seed=1, steps=None,
                               strength=1.0, by=None, accept_cloud_upload=False, cloud_destination=None, reason=None, why=None, attempt=None)
        with mock.patch.object(C, "require_scene_approved"), mock.patch.object(pv, "pick", return_value="v001"), \
                mock.patch.object(comfy_client, "Comfy", FakeComfy):
            pv.cmd_look(args)
        looks = C.load_state("T1")["looks"]
        return looks[max(looks)]["settings"]

    def test_look_keeps_the_exact_reference(self):
        first = self.look(str(self.still))["reference"]
        self.still.write_bytes(b"edited later")
        second = self.look(str(self.still))["reference"]
        kept = Path(C.shot_dir("T1")) / first["file"]
        self.assertEqual(first["name"], "Approved lab.PNG")
        self.assertEqual(kept.read_bytes(), b"first still")
        self.assertEqual(first["sha256"], C.sha256_file(str(kept)))
        self.assertNotEqual(first["sha256"], second["sha256"])
        sent = [u for u in FakeComfy.uploads if u[0].startswith("reference_")]
        self.assertEqual([b for _, b in sent], [b"first still", b"edited later"])
        self.assertNotEqual(sent[0][0], sent[1][0])
        self.assertIn(sent[0][0], json.dumps(FakeComfy.graphs[0]))
        self.assertNotIn(str(self.ws), json.dumps([first, second]))

    def test_look_without_reference_says_so(self):
        self.assertIsNone(self.look(None)["reference"])
        self.assertFalse([u for u in FakeComfy.uploads if u[0].startswith("reference_")])

    # ---------------------------------------------------------------- approvals over open notes
    def reviewable(self):
        scene, movie = Path(C.blend_path("T1", "v001")), Path(C.shot_dir("T1")) / "blockout.mp4"
        scene.parent.mkdir(parents=True)
        scene.write_bytes(b"scene")
        movie.write_bytes(b"movie")
        with C.Tx("T1") as st:
            st["blockouts"]["v001"] = {"scene_sha256": C.sha256_file(str(scene)), "movie": "blockout.mp4",
                                       "movie_sha256": C.sha256_file(str(movie)), "frames": 48, "size": [64, 64]}

    def note(self, text):
        with mock.patch.object(C, "versions", return_value=["v001"]):
            return C.add_note("T1", "v001", "1", text)

    def test_approval_over_open_notes_is_recorded(self):
        self.reviewable()
        done, left = self.note("fixed"), self.note("fog too thick")
        C.resolve_note("T1", done, "v001")
        with self.assertRaisesRegex(PVError, "1 open note"):
            C.approve("T1", "v001", "scene", "Dir")
        self.assertEqual(C.load_state("T1")["approvals"], [])
        C.approve("T1", "v001", "scene", "Dir", ignore_notes=True)
        C.resolve_note("T1", left, "v001")          # resolving later must not rewrite what was known at approval
        self.assertEqual(C.gate_status("T1", "v001")["scene"]["approval"]["ignored_notes"], [left])
        self.assertTrue(any(f"over open note(s) {left}" in e["msg"] for e in C.load_state("T1")["events"]))

    def test_normal_approval_has_no_override_mark(self):
        self.reviewable()
        self.assertNotIn("ignored_notes", C.approve("T1", "v001", "scene", "Dir", ignore_notes=True))

    def test_note_added_during_approval_still_blocks(self):
        self.reviewable()
        real = C.gate_status

        def slow_gate(*a, **kw):
            g = real(*a, **kw)
            self.note("arrived late")
            return g
        with mock.patch.object(C, "gate_status", slow_gate), self.assertRaisesRegex(PVError, "1 open note"):
            C.approve("T1", "v001", "scene", "Dir")
        self.assertEqual(C.load_state("T1")["approvals"], [])


if __name__ == "__main__":
    unittest.main()
