"""Cancel must also end the job's work inside ComfyUI, and nobody else's. A mock server; the processes that are ended are real."""
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import comfy_client  # noqa: E402
import pvcore as C  # noqa: E402
from studio import attempts as A  # noqa: E402
from studio import jobs as J  # noqa: E402

# The real `look` command; only the scene approval is taken as given.
LOOK = "import sys; sys.path.insert(0,sys.argv.pop(1)); import pv, pvcore as C\n" \
       "C.require_scene_approved=lambda *a,**k:None; pv.pick=lambda a:'v001'; sys.argv[0]='pv.py'; pv.main()"
# Only the client: send a prompt and wait for it.
SEND = "import sys,os; r=sys.argv[1]; sys.path[:0]=[r,r+'/tools']; from comfy_client import Comfy\n" \
       "c=Comfy(sys.argv[2]); p=c.queue({}); print(f'pid={os.getpid()}'); print('sent',flush=True); c.wait(p,poll=0.1); print('finished')"
CLASSES = re.findall(r'"([A-Z]\w+)"', (ROOT / "comfy" / "build_workflow.py").read_text(encoding="utf-8"))


class Quiet(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                                # processes are ended on purpose, so connections break


class MockComfy:
    """One prompt at a time, like ComfyUI. An interrupt works at the next step; older versions ignore the prompt_id."""
    def __init__(self, port=0, old=False, step=0.2):
        self.lock, self.old, self.step = threading.RLock(), old, step
        self.running, self.pending, self.history, self.calls = None, [], {}, []
        self.interrupt = self.closed = False
        self.lose = 0                       # interrupts that arrive just before a prompt starts and are forgotten
        self.hush = False                   # takes connections and never answers
        self.hold = 0                       # seconds between receiving a prompt and queueing it
        self.got = threading.Event()
        me = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, body=None, code=200):
                data = b"" if body is None else json.dumps(body).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass                    # the client was ended

            def do_GET(self):
                while me.hush and not me.closed:
                    time.sleep(0.05)
                with me.lock:
                    if self.path == "/queue":
                        return self.answer({"queue_running": [me.running] if me.running else [], "queue_pending": list(me.pending)})
                    if self.path.startswith("/history/"):
                        pid = self.path.split("/")[-1]
                        return self.answer({pid: me.history[pid]} if pid in me.history else {})
                    self.answer({n: {"input": {}} for n in CLASSES} if self.path == "/object_info" else {})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/upload/image":
                    return self.answer({"name": "x"})
                d = json.loads(raw)
                if self.path == "/prompt":
                    me.got.set()
                    time.sleep(me.hold)
                    return self.answer({"prompt_id": me.add(d["client_id"]), "node_errors": {}})
                with me.lock:
                    me.calls.append((self.path, d))
                    if self.path == "/queue":
                        me.pending = [i for i in me.pending if i[1] not in d["delete"]]
                    elif self.path == "/interrupt" and (me.old or me.running and me.running[1] == d["prompt_id"]):
                        if me.lose:
                            me.lose -= 1
                        else:
                            me.interrupt = True
                self.answer()
        self.srv = Quiet(("127.0.0.1", port), Handler)
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        for f in (self.srv.serve_forever, self.work):
            threading.Thread(target=f, daemon=True).start()

    def add(self, client, seconds=60):
        with self.lock:
            pid = str(uuid.uuid4())
            self.pending.append([0, pid, {}, {"client_id": client, "seconds": seconds}, []])
            return pid

    def work(self):
        while not self.closed:
            with self.lock:
                if self.pending:
                    self.running, self.interrupt = self.pending.pop(0), False
            if self.running:
                end = time.monotonic() + self.running[3]["seconds"]
                while time.monotonic() < end and not self.interrupt and not self.closed:
                    time.sleep(self.step)
                with self.lock:
                    ok = not self.interrupt
                    self.history[self.running[1]] = {"status": {"status_str": "success" if ok else "error", "completed": ok, "messages": [] if ok else [["execution_interrupted", {}]]}, "outputs": {}}
                    self.running = None
            time.sleep(0.02)

    def ids(self):
        with self.lock:
            return ([self.running[1]] if self.running else []) + [i[1] for i in self.pending]

    def close(self):
        if not self.closed:
            self.closed = True
            self.srv.shutdown()
            self.srv.server_close()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        shutil.copy(ROOT / "pixelverse.toml", self.ws)
        old = C.cfg()["_file"]
        C.load_config(str(self.ws / "pixelverse.toml"))
        self.addCleanup(C.load_config, old)
        self.script = SEND

    def comfy(self, **k):
        s = MockComfy(**k)
        self.addCleanup(s.close)
        return s

    def manager(self):
        m = J.Manager(str(self.ws / ".pv"))
        m.ended = A.job_ended
        self.addCleanup(m.stop)
        p = mock.patch.object(J, "cli_cmd", lambda argv: [sys.executable, "-c", self.script, str(ROOT), *argv])
        p.start()
        self.addCleanup(p.stop)
        return m

    def until(self, test, seconds=30):
        t0 = time.time()
        while not test():
            self.assertLess(time.time() - t0, seconds)
            time.sleep(0.02)

    def ended(self, m, jid):
        self.until(lambda: jid not in m.active and m.jobs[jid]["status"] not in ("queued", "running"))
        return m.jobs[jid]

    def left(self):
        return [p.name for p in (self.ws / ".pv").glob("*.comfy.json*")]


class ReleaseTests(Case):
    def test_a_running_look_is_stopped(self):
        """The real command, from the button to the graphics card."""
        s, m = self.comfy(), self.manager()
        self.script = LOOK
        toml = self.ws / "pixelverse.toml"
        toml.write_text(re.sub(r"http://127\.0\.0\.1:8188", s.url, toml.read_text(encoding="utf-8")), encoding="utf-8")
        C.load_config(str(toml))
        self.assertEqual(C.cfg()["comfy"]["url"], s.url)
        guides = Path(C.ver_dir("T1", "v001")) / "guides_preview"
        guides.mkdir(parents=True)
        (guides / "guides.json").write_text(json.dumps({"frames_in": 2}))
        for n in ("guide_depth.mp4", "guide_mask.mp4"):
            (guides / n).write_bytes(b"guide")
        rec = A.plan("T1", "look", "v001", "gpu")
        jid = m.submit("look", ["look", "T1", "--prompt", "lab", "--attempt", rec["id"]], "gpu", "T1")
        try:
            self.until(lambda: s.running)
        except AssertionError:
            self.fail(m.tail(jid))
        ours, other = s.running[1], s.add("someone else")
        m.cancel(jid)
        j = self.ended(m, jid)
        self.assertEqual((j["status"], j["note"], self.left()), ("cancelled", "none of its work is left in ComfyUI", []))
        self.assertEqual(A._load("T1", rec["id"])["status"], "cancelled")
        self.until(lambda: s.running)
        self.assertEqual((s.ids(), s.calls), ([other], [("/interrupt", {"prompt_id": ours})]))       # the next one goes on

    def test_a_waiting_prompt_is_removed_and_the_running_one_goes_on(self):
        for old in (False, True):
            with self.subTest(old=old):
                s, m = self.comfy(old=old), self.manager()
                first, last = s.add("someone else"), None
                self.until(lambda: s.running)
                jid = m.submit("x", [s.url], "gpu")
                self.until(lambda: "sent" in m.tail(jid).splitlines())
                ours, last = s.pending[0][1], s.add("another")
                m.cancel(jid)
                self.assertEqual(self.ended(m, jid)["note"], "none of its work is left in ComfyUI")
                self.assertEqual((s.ids(), s.calls), ([first, last], [("/queue", {"delete": [ours]})]))

    def test_an_older_comfyui_is_only_interrupted_while_ours_runs(self):
        s, m = self.comfy(old=True), self.manager()
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: s.running)
        other = s.add("someone else")
        m.cancel(jid)
        self.ended(m, jid)
        self.until(lambda: s.running)
        time.sleep(0.5)
        self.assertEqual((s.ids(), len(s.calls)), ([other], 1))

    def test_cut_off_while_sending(self):
        s, m = self.comfy(), self.manager()
        s.hold = 2
        jid = m.submit("x", [s.url], "gpu")
        self.assertTrue(s.got.wait(20))
        m.cancel(jid)                                                   # ComfyUI has the prompt, but nobody knows its number yet
        self.ended(m, jid)
        self.assertEqual((s.ids(), len(s.history), self.left()), ([], 1, []))

    def test_a_lost_interrupt_is_sent_again(self):
        s, m = self.comfy(), self.manager()
        s.lose = 1
        with mock.patch.object(comfy_client.Comfy, "RESEND", 1.0):
            jid = m.submit("x", [s.url], "gpu")
            self.until(lambda: s.running)
            m.cancel(jid)
            self.ended(m, jid)
        self.assertEqual((s.ids(), len(s.calls)), ([], 2))

    def test_a_job_that_dies_leaves_nothing_running(self):
        s, m = self.comfy(), self.manager()
        self.script = SEND.replace("c.wait(p,poll=0.1)", "sys.exit(3)")
        jid = m.submit("x", [s.url], "gpu")
        self.assertEqual((self.ended(m, jid)["status"], s.ids(), self.left()), ("failed", [], []))

    def test_a_finished_job_stops_nothing(self):
        s, m = self.comfy(), self.manager()
        real = s.add
        s.add = lambda client: real(client, 0.3)
        jid = m.submit("x", [s.url], "gpu")
        j = self.ended(m, jid)
        self.assertEqual((j["status"], j.get("note"), s.calls, self.left()), ("done", None, [], []))

    def test_cancelled_before_it_started(self):
        s, m = self.comfy(), self.manager()
        first = m.submit("x", [s.url], "gpu")
        second = m.submit("y", [s.url], "gpu")
        self.until(lambda: s.running)
        m.cancel(second)
        self.assertEqual((self.ended(m, second)["status"], len(s.ids()), s.calls), ("cancelled", 1, []))
        self.assertEqual(m.jobs[first]["status"], "running")
        real = J.subprocess.Popen                                       # cancelled while its process is being created

        def popen(cmd, **k):
            if self.script in cmd:
                m.cancel(third)
            return real(cmd, **k)
        m.cancel(first)
        self.ended(m, first)
        with mock.patch.object(J.subprocess, "Popen", popen), m.lock:
            third = m.submit("z", [s.url], "gpu")
            m.lock.release()
            try:
                self.ended(m, third)
            finally:
                m.lock.acquire()
        self.assertEqual((m.jobs[third]["status"], s.ids()), ("cancelled", []))

    def test_comfyui_does_not_answer(self):
        """Studio says so, and tries again at its next start, whichever address is set by then."""
        s, m = self.comfy(), self.manager()
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: "sent" in m.tail(jid).splitlines())
        client = json.loads((self.ws / ".pv" / (jid + ".comfy.json")).read_text())["client_id"]
        s.close()
        m.cancel(jid)
        j = self.ended(m, jid)
        self.assertEqual((j["status"], j["note"][:23], len(self.left())), ("cancelled", "ComfyUI did not answer;", 2))
        m.stop()
        s2 = self.comfy(port=s.port)
        s2.add(client)
        other = s2.add("someone else")
        m2 = self.manager()
        self.assertEqual(self.ended(m2, jid)["note"], "none of its work is left in ComfyUI")
        self.assertEqual((s2.ids(), self.left()), ([other], []))

    def test_closing_the_app(self):
        s, m = self.comfy(step=0.01), self.manager()
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: s.running)
        t0 = time.time()
        m.stop()
        self.assertLess(time.time() - t0, 7)
        self.assertEqual((s.ids(), m.jobs[jid]["status"]), ([], "cancelled"))

    def test_closing_the_app_while_comfyui_is_slow(self):
        s, m = self.comfy(step=9), self.manager()
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: s.running)
        t0 = time.time()
        m.stop()
        self.assertLess(time.time() - t0, 9)
        self.assertEqual((s.interrupt, len(self.left())), (True, 2))    # told to stop, and looked at again at the next start
        self.ended(m, jid)


if __name__ == "__main__":
    unittest.main()
