"""Work that disappears in ComfyUI, and work left there after Studio was ended by force. A mock server; the processes are real."""
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_release import Case, Quiet, ROOT, SEND  # noqa: E402

# Studio itself, for ending it by force.
STUDIO = "import sys,time; sys.path.insert(0,sys.argv[1]); import pvcore as C; C.load_config(sys.argv[2]); from studio import jobs as J\n" \
         "J.cli_cmd=lambda a:[sys.executable,'-c',sys.argv[4],sys.argv[1],*a]; m=J.Manager(sys.argv[3]); print(m.submit('x',[sys.argv[5]],'gpu'),flush=True); time.sleep(90)"


class LeftoverTests(Case):
    # ---------------------------------------------------------------- work that disappears in ComfyUI
    def fails(self, s, act, before=None):
        m = self.manager()
        if before:
            before()
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: "sent" in m.tail(jid).splitlines())
        act()
        self.assertEqual(self.ended(m, jid)["status"], "failed")
        self.assertEqual(self.left(), [])
        return m.tail(jid)

    def test_deleted_while_waiting(self):
        s = self.comfy()
        s.add("someone else")
        self.until(lambda: s.running)
        self.assertIn("no longer has this work", self.fails(s, lambda: s.pending.clear()))
        self.assertEqual((len(s.ids()), s.calls), (1, []))

    def test_stopped_by_hand(self):
        s = self.comfy()

        def act():
            self.until(lambda: s.running)
            s.interrupt = True
        self.assertIn("this was stopped in ComfyUI", self.fails(s, act))

    def test_comfyui_restarted(self):
        s, new = self.comfy(), []

        def act():
            s.close()
            time.sleep(1)
            new.append(self.comfy(port=s.port))
            new[0].add("someone else")
        self.assertIn("ComfyUI was restarted", self.fails(s, act))
        self.assertEqual((len(new[0].ids()), new[0].calls), (1, []))

    def test_a_short_silence_does_not_lose_the_look(self):
        s, m = self.comfy(), self.manager()
        real = s.add
        s.add = lambda client: real(client, 3)
        jid = m.submit("x", [s.url], "gpu")
        self.until(lambda: s.running)
        s.srv.shutdown()
        s.srv.server_close()
        time.sleep(1.5)
        s.srv = Quiet(("127.0.0.1", s.port), s.srv.RequestHandlerClass)
        threading.Thread(target=s.srv.serve_forever, daemon=True).start()
        self.assertEqual((self.ended(m, jid)["status"], s.calls), ("done", []))

    def test_comfyui_closed_or_stuck_for_good(self):
        self.script = SEND.replace("c=Comfy", "Comfy.OUTAGE=2; Comfy.ANSWER=1; c=Comfy")
        for stuck in (False, True):
            with self.subTest(stuck=stuck):
                s, m = self.comfy(), self.manager()
                jid = m.submit("x", [s.url], "gpu")
                self.until(lambda: "sent" in m.tail(jid).splitlines())
                t0 = time.time()
                if stuck:
                    s.hush = True
                else:
                    s.close()
                self.until(lambda: m.jobs[jid]["status"] == "failed")
                self.assertLess(time.time() - t0, 8)                    # not one long wait after another
                self.assertIn("ComfyUI stopped answering", m.tail(jid))
                s.close()
                self.ended(m, jid)

    # ---------------------------------------------------------------- Studio ended by force
    def forced(self, s):
        """Studio is ended by force during a look. Returns the job and the look's own process."""
        p = subprocess.Popen([sys.executable, "-c", STUDIO, str(ROOT), str(self.ws / "pixelverse.toml"), str(self.ws / ".pv"), self.script, s.url],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        jid = p.stdout.readline().strip()
        log = self.ws / ".pv" / "logs" / (jid + ".log")
        self.until(lambda: log.exists() and "sent" in log.read_text().splitlines())
        self.until(lambda: s.running)
        p.kill()
        p.wait()
        return jid, int(re.search(r"pid=(\d+)", log.read_text()).group(1))

    def test_forced_close_and_the_look_is_gone_too(self):
        s = self.comfy()
        jid, pid = self.forced(s)
        ours, other = s.running[1], s.add("someone else")
        os.kill(pid, signal.SIGTERM)
        m = self.manager()
        self.until(lambda: m.jobs[jid]["note"].endswith("submit it again; none of its work is left in ComfyUI"))
        self.until(lambda: s.running)
        self.assertEqual((s.ids(), s.calls, self.left()), ([other], [("/interrupt", {"prompt_id": ours})], []))

    def test_forced_close_and_the_look_survives(self):
        s = self.comfy()
        real = s.add
        s.add = lambda client: real(client, 9)
        jid, pid = self.forced(s)
        m = self.manager()
        time.sleep(1.5)
        t0 = time.time()
        m.stop()                                                        # closing the app normally does not wait for it, or stop it
        self.assertLess(time.time() - t0, 2)
        m = self.manager()
        self.until(lambda: "finished" in m.tail(jid).splitlines())
        self.assertEqual((s.calls, self.left()), ([], []))

    def test_forced_close_and_the_look_ends_later(self):
        s = self.comfy()
        jid, pid = self.forced(s)
        m = self.manager()
        time.sleep(1.5)
        self.assertEqual((len(s.ids()), s.calls), (1, []))
        os.kill(pid, signal.SIGTERM)
        self.until(lambda: "none of its work is left" in m.jobs[jid]["note"])
        self.assertEqual((s.ids(), len(s.calls), self.left()), ([], 1, []))

    def test_no_sign_whether_the_look_lives(self):
        s = self.comfy()
        jid, pid = self.forced(s)
        os.kill(pid, signal.SIGTERM)
        self.until(lambda: self.gone_lock(jid))
        m = self.manager()
        time.sleep(1.5)
        self.assertEqual((len(s.ids()), s.calls, m.jobs[jid]["status"]), (1, [], "interrupted"))

    def gone_lock(self, jid):
        try:
            os.remove(self.ws / ".pv" / (jid + ".comfy.json.lock"))
            return True
        except OSError:                                                 # its process has not ended yet
            return False


if __name__ == "__main__":
    unittest.main()
