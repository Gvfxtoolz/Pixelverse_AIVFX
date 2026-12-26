"""Attempts: what each look and final render cost. No model runs; processes that are stopped are real."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pv  # noqa: E402
import pvcore as C  # noqa: E402
from pvcore import PVError  # noqa: E402
from studio import attempts as A  # noqa: E402
from studio import sequences as Q  # noqa: E402
from studio import server as SV  # noqa: E402
from studio.jobs import Manager  # noqa: E402

SLEEPER = "import sys,time; sys.path.insert(0,sys.argv[1]); import pvcore as C; C.load_config(sys.argv[2]); from studio import attempts as A\n" \
          "A.BEAT=0.1\nwith A.running('T1',sys.argv[4]) as r:\n A.begun(r); print('on',flush=True); time.sleep(60)"


class AttemptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        shutil.copy(ROOT / "pixelverse.toml", self.ws)
        old = C.cfg()["_file"]
        C.load_config(str(self.ws / "pixelverse.toml"))
        self.addCleanup(C.load_config, old)

    def plan(self, kind="look", shot="T1", **more):
        return A.plan(shot, kind, "v001", more.pop("place", "gpu"), **more)

    def run_one(self, minutes=1.0, error=None, kind="look", shot="T1", result="L", begun=True, **more):
        """A finished attempt of a given length."""
        rec = self.plan(kind, shot, **more)
        try:
            with A.running(shot, rec["id"]) as r:
                if begun:
                    A.begun(r)
                if error:
                    raise error
                r["result"] = result
        except (PVError, RuntimeError, KeyboardInterrupt):
            pass
        rec = A._load(shot, rec["id"])
        if rec["minutes"] is not None:
            rec["minutes"] = minutes
            A._write(rec)
        return rec

    def test_every_ending_is_written(self):
        for error, begun, status in ((None, True, "done"), (PVError("no server"), True, "failed"), (RuntimeError("x"), False, "failed"),
                                     (PVError("not approved"), False, "refused"), (KeyboardInterrupt(), True, "cancelled")):
            rec = self.run_one(error=error, begun=begun)
            self.assertEqual((rec["status"], rec["minutes"] is None), (status, status == "refused"))
        self.assertEqual([p.suffix for p in Path(A._dir("T1")).iterdir()], [".json"] * 5)        # nothing left behind
        t = A.shot_view("T1")["totals"]
        self.assertEqual((t["attempts"], t["gpu_minutes"], t["wasted_minutes"]), (4, 4.0, 3.0))

    def test_failure_text_is_readable(self):
        raw = "execution failed: " + json.dumps(["execution_error", {"node_type": "KSampler", "exception_message": 'Allocation "x" on device\n', "traceback": ["y" * 900]}][1])
        self.assertEqual(self.run_one(error=RuntimeError(raw))["error"], 'ComfyUI: Allocation "x" on device (KSampler)')
        self.assertEqual(self.run_one(error=RuntimeError("plain"))["error"], "RuntimeError: plain")

    def test_written_before_the_work_and_used_once(self):
        rec = self.plan(reason="note", why="N003", by="Sup")
        self.assertEqual(A.of_shot("T1")[0]["status"], "queued")
        with A.running("T1", rec["id"]):
            self.assertEqual(A.of_shot("T1")[0]["status"], "running")
            with A.running("T1", None, kind="final", version="v001", place="render") as inner:       # a step of the same work
                self.assertEqual(inner["id"], rec["id"])
        self.assertEqual(len(A.of_shot("T1")), 1)
        for bad in (rec["id"], "../state", "20260101T000000000000-00000000"):
            with self.assertRaises(PVError):
                with A.running("T1", bad):
                    self.fail("ran")
        with self.assertRaisesRegex(PVError, "reason"):
            self.plan(reason="because")

    def test_first_round_and_later_ones(self):
        self.run_one(error=PVError("crash"), round_="a", reason="first")       # nothing came of the first request
        self.run_one(round_="b", reason="first")
        self.run_one(round_="b", reason="first")
        self.run_one(round_="c", reason="note")
        self.run_one(round_="d", reason="note", error=PVError("no"), begun=False)
        self.run_one(kind="final", place="render", minutes=30)
        self.run_one(round_="e", place="cloud", reason="check", minutes=5)
        v = A.shot_view("T1")
        self.assertEqual([r["later"] for r in v["rows"][::-1]], [False, False, False, True, False, True, True])
        self.assertEqual(v["totals"]["reasons"], {"note": 1, "none": 1, "check": 1})
        self.run_one(place="cloud", minutes=2, error=PVError("x"))
        t = A.shot_view("T1")["totals"]
        self.assertEqual((t["gpu_minutes"], t["wasted_minutes"], t["other_minutes"], t["other_wasted_minutes"]), (34.0, 1.0, 7.0, 2.0))

    def test_looks_from_before_the_record(self):
        with C.Tx("T1") as st:
            st["looks"]["v001-look001"] = {"version": "v001"}
        self.run_one(result="v001-look002")
        v = A.shot_view("T1")
        self.assertEqual((v["unrecorded"], v["rows"][0]["later"]), (1, True))

    def test_killed_without_a_queue(self):
        rec = self.plan()
        p = subprocess.Popen([sys.executable, "-c", SLEEPER, str(ROOT), str(self.ws / "pixelverse.toml"), "-", rec["id"]], stdout=subprocess.PIPE)
        self.assertEqual(p.stdout.readline().strip(), b"on")
        time.sleep(1.5)
        p.kill()
        p.wait()
        p.stdout.close()
        self.assertEqual(A.of_shot("T1")[0]["status"], "running")              # it may still be alive
        with mock.patch.object(A, "LOST", 0.5):
            time.sleep(1)
            r = A.of_shot("T1")[0]
            self.assertEqual(r["status"], "lost")
            self.assertTrue(0.9 / 60 < r["minutes"] < 2.4 / 60, r["minutes"] * 60)       # up to its last sign of life

    def manager(self):
        m = Manager(str(self.ws / ".pv"))
        m.ended = A.job_ended
        self.addCleanup(m.stop)
        return m

    def until(self, test):
        t0 = time.time()
        while not test():
            self.assertLess(time.time() - t0, 30)
            time.sleep(0.05)

    def test_cancelled_in_the_queue(self):
        m, first, second = self.manager(), self.plan(), self.plan()
        cmd = [sys.executable, "-c", SLEEPER, str(ROOT), str(self.ws / "pixelverse.toml"), "-", first["id"]]
        a = m.submit("one", ["look", "T1", "--attempt", first["id"]], "gpu", "T1", cmd=cmd)
        b = m.submit("two", ["look", "T1", "--attempt", second["id"]], "gpu", "T1", cmd=cmd)
        self.until(lambda: A._load("T1", first["id"])["status"] == "running")
        m.cancel(b)
        time.sleep(1)
        m.cancel(a)
        self.until(lambda: A._load("T1", first["id"])["status"] != "running")
        r, w = A._load("T1", first["id"]), A._load("T1", second["id"])
        self.assertEqual((r["status"], w["status"], w["minutes"]), ("cancelled", "cancelled", None))
        self.assertGreater(r["minutes"], 0.9 / 60)
        self.assertEqual(A.shot_view("T1")["totals"]["attempts"], 1)           # the one that never started cost nothing

    def test_job_that_cannot_start_or_dies(self):
        m, one, two = self.manager(), self.plan(), self.plan()
        m.submit("x", ["look", "T1", "--attempt", one["id"]], "cpu", "T1", cmd=[str(self.ws / "none.exe")])
        m.submit("y", ["look", "T1", "--attempt", two["id"]], "cpu", "T1", cmd=[sys.executable, "-c", "import os; os._exit(3)"])
        self.until(lambda: all(r["status"] == "failed" for r in A.of_shot("T1")))
        self.assertEqual([r["minutes"] for r in A.of_shot("T1")], [None, None])

    def test_queue_text_after_the_app_was_closed(self):
        """Work can go on without the app, so the text follows the record at every look, whatever was said before."""
        rec, dead = self.plan(), self.plan()
        now, base = time.time(), A.CLOSED + "; submit it again"
        jobs = [{"id": str(i), "status": "interrupted", "note": base, "argv": ["look", "T1", "--attempt", r["id"]]} for i, r in enumerate((rec, dead))]
        jobs += [{"id": "2", "status": "interrupted", "note": base, "argv": ["blockout", "T1"]}, {"id": "3", "status": "failed", "note": "x", "argv": jobs[0]["argv"]}]
        A._write(dict(dead, status="lost"))

        def said(**k):
            A._write(dict(rec, started=C.now(), t0=now, **k))
            got = [j["note"] for j in A.after_closing(jobs)]
            self.assertEqual(got[1:], [base, base, "x"])
            return got[0]
        alive = Path(A._file("T1", rec["id"], ".alive"))
        alive.touch()
        self.assertIn("may still be working by itself", said(status="running"))
        jobs[0]["note"] = base + "; none of its work is left in ComfyUI"        # its process is known to be gone
        self.assertEqual(said(status="running"), jobs[0]["note"])
        jobs[0]["note"] = base
        os.utime(alive, (now - 300, now - 300))
        self.assertEqual(said(status="running"), base)
        self.assertIn("it finished by itself; result: v001-look007", said(status="done", result="v001-look007"))
        self.assertIn("failed by itself: no memory", said(status="failed", error="no memory"))
        self.assertEqual(jobs[0]["note"], base)                                  # nothing is stored

    def test_closed_while_waiting(self):
        waiting, alive = self.plan(), self.plan()
        now = time.time()
        A._write(dict(alive, status="running", started=C.now(), t0=now - 600))
        Path(A._file("T1", alive["id"], ".alive")).touch()
        (self.ws / ".pv").mkdir()
        (self.ws / ".pv" / "jobs.json").write_text(json.dumps([
            {"id": str(i), "title": "x", "shot": "T1", "lane": "gpu", "argv": ["look", "T1", "--attempt", r["id"]], "status": s, "created": str(i), "log": ""}
            for i, (r, s) in enumerate(((waiting, "queued"), (alive, "running")))]))
        app = SV.App(str(self.ws))
        self.addCleanup(app.jobs.stop)
        self.assertEqual({r["id"]: r["status"] for r in A.of_shot("T1")}, {waiting["id"]: "lost", alive["id"]: "running"})
        self.assertEqual(A.shot_view("T1")["totals"]["attempts"], 1)
        os.utime(A._file("T1", alive["id"], ".alive"), (now - 300, now - 300))
        r = next(r for r in A.of_shot("T1") if r["id"] == alive["id"])
        self.assertEqual((r["status"], round(r["minutes"])), ("lost", 5))

    def test_the_app_writes_one_per_look(self):
        app = SV.App.__new__(SV.App)
        jobs = []
        app.shot, app.ver = lambda s: s, lambda s, v: v or "v001"
        app.jobs = SimpleNamespace(submit_pv=lambda title, args, shot, after=None: jobs.append(args) or str(len(jobs)))
        app.action_variants({"shot": "T1", "by": "Sup", "reason": "note", "why": "N003", "variants": [{"seed": 1}, {"seed": 2}]})
        with self.assertRaises(PVError):
            app.action_variants({"shot": "T1", "reason": "bad", "variants": [{"seed": 1}]})
        rows = A.of_shot("T1")
        self.assertEqual({a[a.index("--attempt") + 1] for a in jobs}, {r["id"] for r in rows})
        self.assertEqual(len({r["round"] for r in rows}), 1)
        self.assertEqual({(r["reason"], r["why"], r["by"], r["place"], r["status"]) for r in rows}, {("note", "N003", "Sup", "gpu", "queued")})
        with mock.patch.object(C, "tools_python"):
            app.action_run({"shot": "T1", "action": "final"})
            self.assertEqual(len(A.of_shot("T1")), 2)                          # a plan costs nothing
            app.action_run({"shot": "T1", "action": "final", "confirm": True, "reason": "fault", "by": "Sup"})
        self.assertEqual(sorted(r["type"] for r in A.of_shot("T1")), ["final", "look", "look"])

    def test_command_line_is_recorded_too(self):
        args = SimpleNamespace(shot="T1", version="v001", provider=None, attempt=None, reason="check", why="", by="Sup", seed=1, strength=1.0)
        with mock.patch.object(pv, "_look", lambda a, v, rec: A.begun(rec) or "v001-look001"):
            pv.cmd_look(args)
        with self.assertRaises(PVError):
            pv.cmd_look(args)                                                  # the scene is not approved
        rows = A.of_shot("T1")
        self.assertEqual(sorted((r["status"], r["result"], r["reason"]) for r in rows), [("done", "v001-look001", "check"), ("refused", None, "check")])
        released = {"scene": {"approval": {"by": "D"}}, "look": {"approval": {"by": "D"}}, "sequence": None}
        final = SimpleNamespace(shot="T2", version="v001", confirm=True, attempt=None, reason="note", why="", by="Sup")
        with mock.patch.object(C, "require_released", return_value=released), mock.patch.object(pv, "_exr"), \
                mock.patch.object(pv, "cmd_verify", side_effect=PVError("bad frame")), self.assertRaises(PVError):
            pv.cmd_final(final)
        self.assertEqual([(r["type"], r["status"], r["error"]) for r in A.of_shot("T2")], [("final", "failed", "bad frame")])
        with mock.patch.object(C, "require_released"), mock.patch.object(pv, "_exr"):
            pv.cmd_exr(SimpleNamespace(shot="T3", version="v001", kind="final"))
            pv.cmd_exr(SimpleNamespace(shot="T3", version="v001", kind="preview"))
        self.assertEqual(len(A.of_shot("T3")), 1)

    def test_sequence_totals(self):
        for shot in ("T1", "T2"):
            p = Path(C.blend_path(shot, "v001"))
            p.parent.mkdir(parents=True)
            p.write_bytes(b"x")
        self.run_one()                                                         # before the shot joined
        Q.act({"action": "reel_add", "name": "R"})
        Q.act({"action": "sequence_add", "reel": "R01", "id": "SQ010"})
        Q.act({"action": "shot_join", "id": "SQ010", "rev": Q.view("SQ010")["rev"], "shot": "T1", "by": "Sup"})
        self.run_one(minutes=2)
        self.run_one(minutes=3, error=PVError("x"))
        self.run_one(shot="T2")
        v = A.sequence_view("SQ010")
        self.assertEqual(list(v["shots"]), ["T1"])
        self.assertEqual((v["totals"]["attempts"], v["totals"]["later"], v["totals"]["gpu_minutes"]), (2, 2, 5.0))

    def test_damaged_record_is_shown(self):
        self.run_one()
        Path(A._file("T1", "20260101T000000000000-00000000")).write_text("{")
        self.assertEqual([r["status"] for r in A.shot_view("T1")["rows"]], ["done", "unreadable"])


if __name__ == "__main__":
    unittest.main()
