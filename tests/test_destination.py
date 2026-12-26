"""Consent follows the real address. Stand-ins and servers on this computer only; nothing is sent anywhere else.
192.0.2.x is reserved for documentation and belongs to nobody."""
import http.server
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "comfy"), str(ROOT / "tools"), str(ROOT / "tests")]
import comfy_client  # noqa: E402
import pv  # noqa: E402
import pvcore as C  # noqa: E402
from pvcore import PVError  # noqa: E402
from studio import jobs as J  # noqa: E402
from studio import providers as P  # noqa: E402
from studio import server as SV  # noqa: E402
from test_looks import FakeComfy  # noqa: E402

FAR = "http://192.0.2.10:8188"
CUSTOM = {"type": "comfy_custom", "name": "Custom", "local": True, "workflow": {"1": {"class_type": "X", "inputs": {"a": "", "b": "", "c": ""}}},
          "map": {"guide_video": {"node": "1", "input": "a"}, "beauty_video": {"node": "1", "input": "b"}, "reference_image": {"node": "1", "input": "c"}}}


def cloud(base, **extra):
    return {"type": "cloud_http", "name": "Cloud", "base_url": base, "submit": {"path": "/v1/jobs", "files": {"video": "guide_depth.mp4"}}, **extra}


class DestinationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        shutil.copy(ROOT / "pixelverse.toml", self.ws)
        before = dict(C._cfg)
        self.addCleanup(lambda: (C._cfg.clear(), C._cfg.update(before)))
        C.load_config(str(self.ws / "pixelverse.toml"))
        self.still = self.ws / "Hero.png"
        self.still.write_bytes(b"still")
        FakeComfy.uploads, FakeComfy.graphs = [], []

    def comfy_at(self, url):
        C.cfg()["comfy"]["url"] = url

    # ---------------------------------------------------------------- what counts as this computer
    def test_only_loopback_is_local(self):
        for url in ("http://127.0.0.1:8188", "http://127.0.0.1:8188/", "http://LOCALHOST:8188", "http://127.5.5.5", "http://[::1]:8188"):
            with self.subTest(url):
                self.comfy_at(url)
                self.assertTrue(P.describe("w", P.BUILTIN["comfy_wan_vace"])["local"])
        for url in (FAR, "http://render-box:8188", "https://comfy.example.com", "http://0.0.0.0:8188", "http://127.0.0.1.example.com",
                    "http://localhost.example.com", "http://127.0.0.1@example.com", "http://example.com\\@127.0.0.1", "http://exa mple",
                    "http://[broken", "ftp://127.0.0.1", "", "nonsense"):
            with self.subTest(url):
                self.comfy_at(url)
                self.assertFalse(P.describe("w", P.BUILTIN["comfy_wan_vace"])["local"])

    def test_a_local_setting_cannot_remove_consent(self):
        self.assertFalse(P.describe("c", cloud("https://api.example.com", local=True))["local"])
        self.comfy_at(FAR)
        self.assertFalse(P.describe("c", CUSTOM)["local"])

    def test_a_label_can_still_ask_for_consent(self):
        self.assertTrue(P.describe("c", CUSTOM)["local"])
        self.assertFalse(P.describe("c", {**CUSTOM, "local": False})["local"])
        self.assertFalse(P.describe("c", cloud("http://127.0.0.1:9"))["local"])      # may be a gateway to a hosted service

    def test_submit_path_is_part_of_the_address(self):
        self.assertEqual(P.describe("c", cloud("https://api.example.com"))["destination"], "https://api.example.com")
        sneaky = cloud("https://api.example.com")
        sneaky["submit"]["path"] = ".example.net/v1"
        self.assertEqual(P.describe("c", sneaky)["destination"], "https://api.example.com.example.net")

    def test_hosted_service_needs_https_even_with_a_local_looking_name(self):
        ctx = {"gdir": str(self.ws), "prompt": "", "seed": 1, "width": 8, "height": 8, "length": 1, "fps": 24}
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("something was sent")):
            for base in ("http://127.0.0.1.example.com", "http://localhost.example.com", "http://api.example.com"):
                with self.subTest(base), self.assertRaisesRegex(PVError, "https"):
                    P.run_cloud_http(ctx, cloud(base), "c")

    # ---------------------------------------------------------------- the look job
    def look(self, provider=None, ref=None, accept=False, dest=None, provs=None):
        guides = Path(C.ver_dir("T1", "v001")) / "guides_preview"
        guides.mkdir(parents=True, exist_ok=True)
        (guides / "guides.json").write_text(json.dumps({"frames_in": 2}))
        for name in ("guide_depth.mp4", "guide_mask.mp4", "guide_beauty.mp4"):
            (guides / name).write_bytes(b"guide")
        args = SimpleNamespace(shot="T1", version="v001", provider=provider, ref=ref, prompt="lab", seed=1, steps=None, strength=1.0,
                               by="Sup", accept_cloud_upload=accept, cloud_destination=dest, reason=None, why=None, attempt=None)
        with mock.patch.object(C, "require_scene_approved"), mock.patch.object(pv, "pick", return_value="v001"), \
                mock.patch.object(comfy_client, "Comfy", FakeComfy), \
                mock.patch.object(P, "load_providers", return_value={**P.BUILTIN, **(provs or {})}):
            pv.cmd_look(args)

    def test_comfyui_on_another_computer_needs_consent(self):
        self.comfy_at(FAR)
        for provider in (None, "mine"):
            with self.subTest(provider), self.assertRaisesRegex(PVError, "leave this computer") as e:
                self.look(provider, str(self.still), provs={"mine": CUSTOM})
            for text in (FAR, "guide_depth.mp4", "Hero.png"):
                self.assertIn(text, str(e.exception))
        self.assertEqual((FakeComfy.uploads, FakeComfy.graphs), ([], []))
        self.assertEqual(C.load_state("T1")["looks"], {})

    def test_consent_is_logged_and_lists_every_file_sent(self):
        self.comfy_at(FAR)
        for provider, listed in ((None, ["guide_depth.mp4", "guide_mask.mp4", "Hero.png"]), ("mine", ["guide_depth.mp4", "guide_beauty.mp4", "Hero.png"])):
            with self.subTest(provider):
                FakeComfy.uploads = []
                self.look(provider, str(self.still), accept=True, dest=FAR, provs={"mine": CUSTOM})
                log = [e["msg"] for e in C.load_state("T1")["events"] if "upload accepted by Sup" in e["msg"]][-1]
                self.assertIn(FAR, log)
                self.assertEqual(sorted(log.rsplit(": ", 1)[1].split(", ")), sorted(listed))
                sent = ["Hero.png" if n.startswith("reference_") else n for n, _ in FakeComfy.uploads]
                self.assertEqual(sorted(sent), sorted(listed))

    def test_consent_for_one_address_is_not_consent_for_another(self):
        self.comfy_at("http://192.0.2.99:8188")
        with self.assertRaisesRegex(PVError, "Nothing was sent"):
            self.look(accept=True, dest=FAR)
        self.assertEqual(FakeComfy.uploads, [])

    def test_comfyui_here_works_without_consent(self):
        self.look()
        self.assertEqual(len(FakeComfy.uploads), 2)
        self.assertFalse([e for e in C.load_state("T1")["events"] if "accepted" in e["msg"]])

    # ---------------------------------------------------------------- the app's queue
    def test_queued_job_keeps_the_address_that_was_shown(self):
        app, jobs = SV.App.__new__(SV.App), []
        app.shot, app.ver = lambda s: s, lambda s, v: v or "v001"
        app.jobs = SimpleNamespace(submit_pv=lambda title, args, shot, after=None: jobs.append(args) or "1")
        self.comfy_at(FAR)
        ask = {"shot": "T1", "variants": [{"seed": 1}], "accept_cloud_upload": True}
        app.action_variants({**ask, "destination": FAR})
        app.action_run({"shot": "T1", "action": "look", "accept_cloud_upload": True})
        self.assertEqual([a[a.index("--cloud-destination") + 1] for a in jobs], [FAR, FAR])
        self.comfy_at("http://192.0.2.99:8188")
        with self.assertRaisesRegex(PVError, "Nothing was queued"):
            app.action_variants({**ask, "destination": FAR})
        self.assertEqual(len(jobs), 2)

    def test_queue_lane_ignores_the_local_setting(self):
        lanes = []
        manager = SimpleNamespace(submit=lambda title, args, lane, shot, after: lanes.append(lane))
        provs = {**P.BUILTIN, "c": cloud("https://api.example.com", local=True)}
        with mock.patch.object(P, "load_providers", return_value=provs):
            for pid in ("c", "comfy_wan_vace"):
                J.Manager.submit_pv(manager, "Look", ["look", "T1", "--provider", pid])
        self.assertEqual(lanes, ["cloud", "gpu"])

    # ---------------------------------------------------------------- the connection itself
    def test_system_proxy_never_carries_local_files(self):
        hits = {"proxy": [], "comfy": []}

        def serve(name):
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_POST(self):
                    hits[name].append(self.rfile.read(int(self.headers["Content-Length"])))
                    body = b'{"name": "guide.mp4"}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
            return f"http://127.0.0.1:{s.server_address[1]}"
        guide = self.ws / "guide.mp4"
        guide.write_bytes(b"private guide")
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "no_proxy", "all_proxy")}
        with mock.patch.dict(os.environ, {**env, "http_proxy": serve("proxy")}, clear=True):
            comfy_client.Comfy(serve("comfy"), timeout=10).upload(str(guide))
        self.assertEqual(hits["proxy"], [])
        self.assertIn(b"private guide", hits["comfy"][0])

    def test_bad_address_is_a_plain_error(self):
        self.assertFalse(comfy_client.Comfy("nonsense").alive())
        self.comfy_at("nonsense")
        with self.assertRaisesRegex(PVError, "no valid service address"):
            self.look(accept=True)


if __name__ == "__main__":
    unittest.main()
