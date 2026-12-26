"""An API key stays with the service it belongs to. Two servers on this computer (different ports are different
origins) and a made-up key; no real service is contacted."""
import http.server
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]
from pvcore import PVError  # noqa: E402
from studio import providers as P  # noqa: E402

KEY = "made-up-key"


class RedirectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "guide_depth.mp4").write_bytes(b"private guide")
        self.seen, self.go = [], {}         # (server, method, path, headers, body); (server, path) -> redirect target
        self.api, self.other = self.serve("api"), self.serve("other")
        for patch in (mock.patch.object(P.secrets, "get_secret", return_value=KEY),
                      mock.patch.object(P, "frames_from_video", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)

    def serve(self, name):
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                test.seen.append((name, self.command, self.path, str(self.headers), body))
                target = test.go.get((name, self.path))
                reply = b"" if target else json.dumps({"id": "7", "status": "succeeded", "url": "/out.mp4"}).encode()
                self.send_response(302 if target else 200)
                if target:
                    self.send_header("Location", target)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)
            do_POST = do_GET
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return f"http://127.0.0.1:{s.server_address[1]}"

    def run_job(self, base=None, header="Authorization", poll_path="/jobs/{id}"):
        provider = {"type": "cloud_http", "base_url": base or self.api, "auth": {"header": header},
                    "submit": {"path": "/submit", "files": {"video": "guide_depth.mp4"}}, "job_id_path": "id",
                    "poll": {"path": poll_path, "status_path": "status", "interval": 0}, "result_path": "url"}
        ctx = {"gdir": str(self.dir), "ldir": str(self.dir), "prompt": "", "seed": 1, "width": 8, "height": 8, "length": 1, "fps": 24}
        return P.run_cloud_http(ctx, provider, "c")

    def keyed(self, name):
        """For each request that server got: did it carry the key?"""
        return [KEY in headers for server, _, _, headers, _ in self.seen if server == name]

    # ---------------------------------------------------------------- redirects
    def test_redirect_to_another_origin_gets_no_key(self):
        for step in ("/submit", "/jobs/7", "/out.mp4"):
            for header in ("Authorization", "X-API-Key"):
                with self.subTest(step=step, header=header):
                    self.seen.clear()
                    self.go = {("api", step): self.other + "/elsewhere"}
                    self.run_job(header=header)
                    self.assertEqual(self.keyed("other"), [False])
                    self.assertEqual(self.keyed("api"), [True] * 3)
                    self.assertFalse([s for s in self.seen if s[0] == "other" and b"private guide" in s[4]])

    def test_redirect_within_the_service_keeps_the_key(self):
        self.go = {("api", "/jobs/7"): "/jobs/7/", ("api", "/out.mp4"): self.api + "/files/out.mp4"}
        self.run_job()
        self.assertEqual(self.keyed("api"), [True] * 5)

    def test_key_does_not_come_back_after_leaving(self):
        self.go = {("api", "/out.mp4"): self.other + "/hop", ("other", "/hop"): self.api + "/back"}
        self.run_job()
        self.assertEqual(self.keyed("other"), [False])
        self.assertEqual([KEY in s[3] for s in self.seen if s[2] == "/back"], [False])

    def test_redirect_with_a_login_in_the_address_is_refused(self):
        self.go = {("api", "/out.mp4"): self.other.replace("//", "//user:pass@") + "/x"}
        with self.assertRaisesRegex(Exception, "not valid"):
            self.run_job()
        self.assertEqual(self.keyed("other"), [])

    # ---------------------------------------------------------------- addresses named by the service or its definition
    def capture(self, result, base="https://api.example.com", **kw):
        """Nothing is opened: record which addresses would have been given the key."""
        sent = {}

        def fake(_, req, *a, **k):
            sent[req.full_url] = KEY in str(req.headers)
            return io.BytesIO(json.dumps({"id": "7", "status": "succeeded", "url": result}).encode())
        with mock.patch("urllib.request.OpenerDirector.open", fake):
            self.run_job(base=base, **kw)
        return sent

    def test_result_link_gets_the_key_only_on_the_same_origin(self):
        for result, url, key in (
                ("/out.mp4", "https://api.example.com/out.mp4", True),
                ("https://api.example.com/out.mp4", "https://api.example.com/out.mp4", True),
                ("https://api.example.com:443/out.mp4", "https://api.example.com:443/out.mp4", True),
                ("https://cdn.example.net/out.mp4", "https://cdn.example.net/out.mp4", False),
                ("https://api.example.com.example.net/out.mp4", "https://api.example.com.example.net/out.mp4", False),
                (".example.net/out.mp4", "https://api.example.com.example.net/out.mp4", False),
                ("https://api.example.com:444/out.mp4", "https://api.example.com:444/out.mp4", False),
                ("http://api.example.com/out.mp4", "http://api.example.com/out.mp4", False)):
            with self.subTest(result):
                self.assertIs(self.capture(result)[url], key)

    def test_result_link_with_a_login_in_the_address_is_refused(self):
        with self.assertRaisesRegex(PVError, "not valid"):
            self.capture("https://api.example.com@example.net/out.mp4")

    def test_status_check_on_another_origin_gets_no_key(self):
        sent = self.capture("/out.mp4", poll_path=".example.net/{id}")
        self.assertIs(sent["https://api.example.com.example.net/7"], False)


if __name__ == "__main__":
    unittest.main()
