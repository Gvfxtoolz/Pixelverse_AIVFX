"""Reels, sequences, rough edit intake and plates, with generated movies only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pvcore as C  # noqa: E402
from pvcore import PVError  # noqa: E402
from studio import sequences as Q  # noqa: E402
from studio import server as SV  # noqa: E402


def level(cut):
    return (30 if cut % 2 else 180) + cut % 5 * 12


def movie(path, lengths, rate="24", levels=None):
    """Every cut is one flat grey, so a picture shows which cut it came from."""
    raw = b"".join(bytes([(levels or {}).get(i, level(i))]) * (64 * 36 * 3) * n for i, n in enumerate(lengths))
    subprocess.run([C.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x36", "-r", rate, "-i", "-",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(path)], input=raw, check=True)
    return str(path)


def grey(jpg):
    r = subprocess.run([C.ffmpeg(), "-v", "error", "-i", "-", "-vf", "format=rgb24,crop=1:1:100:100", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       input=jpg, capture_output=True, check=True)
    return r.stdout[0]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ws = self.dir / "ws"
        self.ws.mkdir()
        shutil.copy(ROOT / "pixelverse.toml", self.ws)
        old = C.cfg()["_file"]
        C.load_config(str(self.ws / "pixelverse.toml"))
        self.addCleanup(C.load_config, old)

    def act(self, action, sid="SQ010", **body):
        d = {"action": action, "by": "Sup", **body}
        if action not in Q.FILM_ACTIONS:
            d.setdefault("rev", Q.view(sid)["rev"])
            d["id"] = sid
        return Q.act(d)

    def sequence(self, sid="SQ010", **more):
        if not Q.overview()["reels"]:
            self.act("reel_add", name="Reel 1")
        self.act("sequence_add", reel="R01", id=sid, **more)

    def take_in(self, lengths, sid="SQ010", name="edit.mp4", **more):
        job = self.act("edit_add", sid, path=movie(self.dir / name, lengths, **more))["job"][1]
        self.assertEqual(job[:2], ["sequence-edit", sid])
        Q.scan_edit(*job[1:])
        return Q.view(sid)["intake"]

    def confirm(self, i, number, sid="SQ010", **more):
        e = Q.view(sid)["intake"]
        self.act("row_save", sid, edit=e["id"], row=e["rows"][i]["id"], decision="confirm", number=number, **more)

    def apply(self, sid="SQ010"):
        e = Q.view(sid)["intake"]
        self.act("edit_apply", sid, edit=e["id"], changes=e["changes"])
        return {s["number"]: s for s in Q.view(sid)["shots"]}

    def scene(self, shot):
        p = Path(C.blend_path(shot, "v001"))
        p.parent.mkdir(parents=True)
        p.write_bytes(b"scene " + shot.encode())
        return p

    def released(self, shot):
        """Approve both gates over stand-in files."""
        self.scene(shot)
        for n in ("b.mp4", "l.mp4"):
            Path(C.shot_dir(shot), n).write_bytes(n.encode())
        sha, look = C.live_sha(shot, "v001"), Path(C.shot_dir(shot), "l.mp4")
        with C.Tx(shot) as st:
            st["blockouts"]["v001"] = {"scene_sha256": sha, "movie": "b.mp4", "movie_sha256": C.sha256_file(look.with_name("b.mp4")), "frames": 1, "size": [1, 1]}
            st["looks"]["L1"] = {"id": "L1", "version": "v001", "time": "1", "movie": "l.mp4", "movie_sha256": C.sha256_file(look), "scene_sha256": sha,
                                 "frames": 1, "size": [1, 1], "settings": {}}
        C.approve(shot, "v001", "scene", "Dir")
        C.approve(shot, "v001", "look", "Dir")


class ReadingTests(unittest.TestCase):
    def test_timecode(self):
        self.assertEqual(Q.timecode("01:00:00:00", 24, False), 86400)
        self.assertEqual(Q.timecode("00:00:59;29", 29.97, True), 1799)
        self.assertEqual(Q.timecode("00:01:00;02", 29.97, True), 1800)
        self.assertEqual(Q.timecode("00:10:00;00", 29.97, True), 17982)
        self.assertEqual(Q.timecode("01:00:00;00", 59.94, True), 215784)
        for bad, fps, drop in (("00:00:00:24", 24, False), ("00:61:00:00", 24, False), ("00:00:00;00", 25, True)):
            with self.assertRaises(PVError):
                Q.timecode(bad, fps, drop)

    def test_edit_list(self):
        events, notes = Q.parse_edl("""TITLE: SQ010
FCM: NON-DROP FRAME
001  A001 V     C        10:00:00:00 10:00:02:00 01:00:00:00 01:00:02:00
* FROM CLIP NAME: SH010_plate
002  A002 V     C        11:00:00:00 11:00:02:00 01:00:02:00 01:00:04:00
M2   A002       048.0                11:00:00:00
003  A003 V     C        12:00:00:00 12:00:00:00 01:00:04:00 01:00:04:00
003  A004 V     D    012 13:00:00:00 13:00:01:00 01:00:04:00 01:00:05:00
* FROM CLIP NAME: OLD
* TO CLIP NAME: NEW
004  A005 A     C        00:00:00:00 00:00:05:00 01:00:00:00 01:00:05:00
005  A006 V2    C        00:00:00:00 00:00:01:00 01:00:00:00 01:00:01:00
""", 24)
        self.assertEqual([(e["event"], e["reel"], e["clip"], e["end"] - e["start"], e["speed"], e["transition"]) for e in events],
                         [("001", "A001", "SH010_plate", 48, None, False), ("002", "A002", "", 48, 2.0, False), ("003", "A004", "NEW", 24, None, True)])
        self.assertEqual(len(notes), 1)
        with self.assertRaisesRegex(PVError, "CMX 3600"):
            Q.parse_edl("<xmeml/>", 24)

    def test_shot_list(self):
        rows = Q.parse_list('\ufeffShot No.;Description;VFX Notes;Frame Count\n 010_A ;"Lab; wide";Replace set;48\n;;;\n0020;;;00:00:02:00\n'.encode())
        self.assertEqual(rows[0], {"number": "010_A", "description": "Lab; wide", "requirement": "Replace set", "frames": 48, "frames_text": ""})
        self.assertEqual((rows[1]["number"], rows[1]["frames"], rows[1]["frames_text"]), ("0020", None, "00:00:02:00"))
        self.assertEqual(Q.parse_list(b"shot\nSH010\n")[0]["number"], "SH010")
        self.assertEqual(Q.parse_list("Shot,Description\n1,caf\u00e9\n".encode("cp1252"))[0]["description"], "caf\u00e9")
        for bad in (b"", b"PK\x03\x04\0\0", b"Name of film,Length\nx,1\n", b"Shot,Description\n,only text\n"):
            with self.assertRaises(PVError):
                Q.parse_list(bad)

    def test_moved(self):
        self.assertEqual(Q._moved(list("abcde"), list("abcde")), set())
        self.assertEqual(Q._moved(list("abcde"), list("bcdea")), {"a"})
        self.assertEqual(Q._moved(list("abcde"), list("axce")), set())


class IntakeTests(Case):
    def test_nothing_changes_without_sequences(self):
        self.released("OLD1")
        g = C.require_released("OLD1", "v001")
        self.assertIsNone(g["sequence"])
        self.assertEqual(Q.overview()["reels"], [])
        self.assertFalse((self.ws / "Sequences").exists())

    def test_one_seven_and_sixty_shots(self):
        for sid, n in (("ONE", 1), ("SEVEN", 7), ("SIXTY", 60)):
            with self.subTest(n):
                self.sequence(sid)
                lengths = [5 + i * 7 % 11 for i in range(n)]
                e = self.take_in(lengths, sid, sid + ".mp4")
                self.assertEqual([r["end"] - r["start"] for r in e["rows"]], lengths)
                self.assertEqual(e["frames"], sum(lengths))
                picks = range(n) if n < 10 else (0, 1, 29, 58, 59)
                for i in picks:          # first and last frame of the cut show that cut
                    r = e["rows"][i]
                    for f in (r["start"], r["end"] - 1):
                        self.assertAlmostEqual(grey(Q.frame_image(sid, "E001", f)), level(i), delta=3)
                numbers = [f"{sid}_{(i + 1) * 10:04d}" for i in range(n)]
                for i, number in enumerate(numbers):
                    self.confirm(i, number, sid)
                shots = self.apply(sid)
                self.assertEqual(list(shots), numbers)
                for s, length in zip(shots.values(), lengths):
                    self.assertEqual((s["frames"]["count"], s["frames"]["basis"], s["frames"]["confirmed"]), (length, "measured from edit", None))
                    self.assertEqual((s["shot"], s["exists"]), (s["number"], False))

    def test_every_row_needs_a_decision(self):
        self.sequence()
        self.take_in([10, 12, 14])
        self.confirm(0, "SH010")
        e = Q.view("SQ010")["intake"]
        self.assertIsNone(e["changes"])
        with self.assertRaisesRegex(PVError, "2 row"):
            self.act("edit_apply", edit="E001", changes=None)
        with self.assertRaisesRegex(PVError, "shot number|number"):
            self.confirm(1, " ")
        with self.assertRaisesRegex(PVError, "name"):
            self.act("row_save", edit="E001", row=e["rows"][1]["id"], decision="confirm", number="SH020", by=" ")
        self.act("row_save", edit="E001", row=e["rows"][1]["id"], decision="skip", reason="clean")
        self.confirm(2, "SH030")
        with self.assertRaisesRegex(PVError, "different from the ones shown"):
            self.act("edit_apply", edit="E001", changes={})
        self.assertEqual(list(self.apply()), ["SH010", "SH030"])

    def test_frame_counts(self):
        self.sequence()
        self.take_in([10, 12, 14])
        self.confirm(0, "SH010", given=10)
        self.confirm(1, "SH020", given="20")
        self.confirm(2, "SH030")
        self.assertIn("20 frames given, the cut has 12", Q.view("SQ010")["intake"]["rows"][1]["flags"])
        s = self.apply()
        self.assertEqual([(x["frames"]["count"], bool(x["frames"]["confirmed"])) for x in s.values()], [(10, True), (20, False), (14, False)])
        self.act("frames_confirm", uid=s["SH030"]["uid"], count=16)
        f = Q.view("SQ010")["shots"][2]["frames"]
        self.assertEqual((f["count"], f["basis"], f["confirmed"]["by"]), (16, "entered by Sup", "Sup"))
        for bad in (0, -1, "1.5", True, None):
            with self.assertRaises(PVError):
                self.act("frames_confirm", uid=s["SH030"]["uid"], count=bad)

    def test_numbers_are_flagged_never_changed(self):
        self.sequence()
        self.take_in([10] * 6)
        for i, n in enumerate(("sh 010/A", "SH020", "SH030", "SH050")):
            self.confirm(i, n)
        with self.assertRaisesRegex(PVError, "already confirmed for another cut"):
            self.confirm(4, "SH020")
        e = Q.view("SQ010")["intake"]
        self.act("row_save", edit="E001", row=e["rows"][1]["id"], decision="confirm", number="SH020", split=True)
        self.confirm(4, "SH020", split=True, given=20)
        self.confirm(5, "sh_050")
        e = Q.view("SQ010")["intake"]
        self.assertTrue(any("SH030 and SH050" in x for x in e["issues"]), e["issues"])
        self.assertIn("shot split across cuts", e["rows"][4]["flags"])
        self.assertIn("nearly the same number as SH050", e["rows"][5]["flags"])
        s = self.apply()
        self.assertEqual(list(s), ["sh 010/A", "SH020", "SH030", "SH050", "sh_050"])
        self.assertIsNone(s["sh 010/A"]["shot"])                 # not a valid folder name: a person links it
        self.assertEqual(s["SH020"]["parts"], [[10, 20], [40, 50]])
        self.assertEqual((s["SH020"]["frames"]["count"], s["SH020"]["frames"]["confirmed"]), (20, None))

    def test_correcting_cuts(self):
        self.sequence()
        self.take_in([10, 12])
        self.confirm(0, "SH010")
        row = Q.view("SQ010")["intake"]["rows"][0]
        for bad in (0, 10, "4", None):
            with self.assertRaises(PVError):
                self.act("cut_split", edit="E001", row=row["id"], frame=bad)
        self.act("cut_split", edit="E001", row=row["id"], frame=4)
        e = Q.view("SQ010")["intake"]
        self.assertEqual([(r["start"], r["end"], r["status"]) for r in e["rows"]], [(0, 4, "draft"), (4, 10, "draft"), (10, 22, "draft")])
        self.act("cut_join", edit="E001", row=row["id"])
        self.act("cut_join", edit="E001", row=row["id"])
        self.assertEqual([(r["start"], r["end"]) for r in Q.view("SQ010")["intake"]["rows"]], [(0, 22)])
        with self.assertRaises(PVError):
            self.act("cut_join", edit="E001", row=row["id"])
        self.act("cuts_picture", edit="E001", threshold=0.3)
        self.assertEqual(len(Q.view("SQ010")["intake"]["rows"]), 2)

    def test_weak_cuts_are_pointed_out(self):
        self.sequence()
        e = self.take_in([20, 20, 20], levels={0: 100, 1: 118, 2: 230})        # the first cut is too weak for the threshold
        self.assertEqual([(r["start"], r["end"]) for r in e["rows"]], [(0, 40), (40, 60)])
        self.assertIn("possible missed cut at frame 21 of the edit", e["rows"][0]["flags"])
        self.assertEqual(e["rows"][1]["flags"], [])
        self.act("cut_split", edit="E001", row=e["rows"][0]["id"], frame=20)
        self.assertEqual([r["flags"] for r in Q.view("SQ010")["intake"]["rows"]], [[], [], []])
        self.assertEqual(Q._possible([0] + [0.1] * 30, 0.3), [])                # steady movement is not a cut

    def test_a_finished_read_does_not_refuse_a_person(self):
        self.sequence()
        self.take_in([10])
        self.confirm(0, "SH010")
        uid = self.apply()["SH010"]["uid"]
        plate = self.act("plate_add", uid=uid, path=movie(self.dir / "p.mov", [10]), clean=True)["job"][1]
        newer = self.act("edit_add", path=movie(self.dir / "v2.mp4", [10, 12]))["job"][1]
        rev = Q.view("SQ010")["rev"]                           # a dialog opened while both are being read
        Q.scan_plate(*plate[1:])
        Q.scan_edit(*newer[1:])
        self.act("shot_edit", rev=rev, uid=uid, description="typed meanwhile", requirement="", treatments=None)
        q = Q.view("SQ010")
        self.assertEqual((q["shots"][0]["description"], q["shots"][0]["plate"]["count"], q["intake"]["status"]), ("typed meanwhile", 10, "draft"))

    def test_list_and_edl(self):
        self.sequence()
        self.take_in([24, 48, 24])
        lst, edl = self.dir / "l.csv", self.dir / "e.edl"
        lst.write_text("Shot,Description,Requirement,Frames\nSH010,Wide,Set,24\nSH020,Close,Scar,50\nSH030,Insert,,24\n")
        edl.write_text("001 A V C 01:00:00:00 01:00:01:00 01:00:00:00 01:00:01:00\n002 B V C 01:00:00:00 01:00:04:00 01:00:01:00 01:00:03:00\n"
                       "003 C V C 01:00:00:00 01:00:01:00 01:00:03:00 01:00:04:00\n")
        self.act("list_add", edit="E001", path=str(lst))
        e = Q.view("SQ010")["intake"]
        self.assertEqual([(r["number"], r["status"]) for r in e["rows"]], [("SH010", "draft"), ("SH020", "draft"), ("SH030", "draft")])
        self.act("cuts_edl", edit="E001", path=str(edl), start="")
        e = Q.view("SQ010")["intake"]
        self.assertEqual([r["end"] - r["start"] for r in e["rows"]], [24, 48, 24])
        self.assertIn("retimed to 200% speed", e["rows"][1]["flags"])
        with self.assertRaisesRegex(PVError, "no event"):
            self.act("cuts_edl", edit="E001", path=str(edl), start="05:00:00:00")
        self.act("cuts_edl", edit="E001", path=str(edl), start="00:59:59:12")
        e = Q.view("SQ010")["intake"]
        self.assertEqual([(r["start"], r["end"]) for r in e["rows"]], [(0, 12), (12, 36), (36, 84), (84, 96)])
        self.assertIn("not in the edit list", e["rows"][0]["flags"])
        self.assertTrue(any("runs past the end" in x for x in e["issues"]))
        self.confirm(0, "SH030")                               # typing a listed number brings its description
        self.assertEqual(Q.view("SQ010")["intake"]["rows"][0]["description"], "Insert")
        self.assertTrue(any("not in the cut: SH010, SH020" in x for x in Q.view("SQ010")["intake"]["issues"]))
        with self.assertRaisesRegex(PVError, "already decided"):
            self.act("cuts_edl", edit="E001", path=str(edl))

    def test_newer_edit_reopens_only_what_changed(self):
        self.sequence()
        self.take_in([10, 12, 14, 16, 18])
        for i, n in enumerate(("SH010", "SH020", "SH030", "SH040", "SH050")):
            self.confirm(i, n, description="d" + n, given=[10, 12, 14, 16, 18][i])
        first = self.apply()
        # SH010 same, SH030 retimed, SH020 moved after it, SH040 gone, SH050 described again, SH060 new
        self.take_in([10, 20, 12, 18, 8], name="v2.mp4")
        for i, (n, d) in enumerate((("SH010", ""), ("SH030", ""), ("SH020", "dSH020"), ("SH050", "new"), ("SH060", ""))):
            self.confirm(i, n, description=d)
        c = Q.view("SQ010")["intake"]["changes"]
        self.assertEqual((c["added"], c["removed"], c["retimed"], c["redescribed"], c["unchanged"]), (["SH060"], ["SH040"], ["SH030"], ["SH050"], 1))
        self.assertEqual(len(c["moved"]), 1)
        s = self.apply()
        self.assertEqual(list(s), ["SH010", "SH030", "SH020", "SH050", "SH060"])
        self.assertEqual(s["SH010"]["pending"], [])
        self.assertEqual(s["SH010"]["frames"], first["SH010"]["frames"])
        self.assertEqual((s["SH030"]["frames"]["count"], s["SH030"]["frames"]["confirmed"]), (20, None))
        self.assertEqual((s["SH050"]["description"], s["SH050"]["description_rev"], s["SH030"]["description"]), ("new", 2, "dSH030"))
        q = Q.view("SQ010")
        self.assertEqual([x["number"] for x in q["omitted"]], ["SH040"])
        self.assertEqual([x["status"] for x in q["edits"]], ["replaced", "active"])
        with self.assertRaisesRegex(PVError, "different from the ones shown"):
            self.act("shot_reviewed", uid=s["SH050"]["uid"], seen=[])
        self.act("shot_reviewed", uid=s["SH050"]["uid"], seen=["new description or treatment"])
        self.assertEqual(Q.view("SQ010")["shots"][3]["pending"], [])
        self.take_in([10, 16], name="v3.mp4")                  # SH040 comes back
        self.confirm(0, "SH010")
        self.confirm(1, "SH040")
        s = self.apply()
        self.assertEqual(s["SH040"]["uid"], first["SH040"]["uid"])
        self.assertEqual([p["what"] for p in s["SH040"]["pending"]], ["back in the edit"])

    def test_final_render_waits_for_the_sequence(self):
        self.sequence()
        self.take_in([10, 12])
        self.confirm(0, "SH010")
        self.confirm(1, "SH020", given=12)
        s = self.apply()
        self.released("SH010")
        with self.assertRaisesRegex(PVError, "sequence SQ010: frame range not confirmed"):
            C.require_released("SH010", "v001")
        self.assertEqual(C.gate_status("SH010", "v001")["look"]["state"], "approved")
        self.act("frames_confirm", uid=s["SH010"]["uid"], count=10)
        self.assertTrue(C.require_released("sh010", "v001") if sys.platform == "win32" else True)
        C.require_released("SH010", "v001")
        self.act("shot_edit", uid=s["SH010"]["uid"], description="other", requirement="", treatments=None)
        with self.assertRaisesRegex(PVError, "changes not reviewed"):
            C.require_released("SH010", "v001")
        self.act("shot_reviewed", uid=s["SH010"]["uid"], seen=["new description or treatment"])
        self.take_in([12], name="v2.mp4")
        C.require_released("SH010", "v001")                    # an edit that is not in use yet changes nothing
        self.confirm(0, "SH020")
        self.apply()
        with self.assertRaisesRegex(PVError, "no longer in the edit"):
            C.require_released("SH010", "v001")
        self.act("shot_take_out", uid=s["SH010"]["uid"], reason="cut")
        C.require_released("SH010", "v001")

    def test_unreadable_record_releases_nothing(self):
        self.released("OLD1")
        self.sequence()
        C.require_released("OLD1", "v001")
        Path(C.film_dir(), "SQ010", "sequence.json").write_text("{broken")
        with self.assertRaisesRegex(PVError, "cannot read the sequence record"):
            C.require_released("OLD1", "v001")
        self.assertTrue(Q.overview()["reels"][0]["sequences"][0]["broken"])

    def test_existing_shots(self):
        self.scene("OLD1")
        self.scene("OLD2")
        self.sequence()
        self.sequence("SQ020")
        self.act("shot_join", shot="OLD1")
        self.act("shot_join", shot="OLD2")
        with self.assertRaisesRegex(PVError, "already in sequence SQ010"):
            self.act("shot_join", "SQ020", shot="old1")
        s = Q.view("SQ010")["shots"]
        self.assertTrue(s[0]["frames"]["confirmed"] and s[0]["exists"])
        self.act("shot_move", uid=s[1]["uid"], step=-1)
        self.assertEqual([x["shot"] for x in Q.view("SQ010")["shots"]], ["OLD2", "OLD1"])
        # An intake row with the name of an existing shot never takes that shot over by itself.
        self.scene("SH010")
        self.take_in([10], "SQ020")
        self.confirm(0, "SH010", "SQ020")
        self.assertIsNone(self.apply("SQ020")["SH010"]["shot"])
        uid = Q.view("SQ020")["shots"][0]["uid"]
        with self.assertRaisesRegex(PVError, "already in sequence SQ010"):
            self.act("shot_link", "SQ020", uid=uid, shot="OLD2")
        self.act("shot_link", "SQ020", uid=uid, shot="sh010")
        s = Q.view("SQ020")["shots"][0]
        self.assertTrue(s["exists"])
        self.assertEqual(s["shot"], "SH010")

    def test_film_structure(self):
        self.act("reel_add", name="Reel 1")
        self.act("reel_add", name="Reel 2")
        self.act("sequence_add", reel="R01", id="SQ010", treatments=["face", "full_cg"])
        self.act("sequence_add", reel="R01", id="SQ020")
        for bad in ("sq010", "..", "a/b", "CON", "x", "-SQ", ".SQ"):
            with self.assertRaises(PVError, msg=bad):
                self.act("sequence_add", reel="R02", id=bad)
        with self.assertRaises(PVError):
            self.act("reel_add", name="reel 1")
        with self.assertRaises(PVError):
            self.act("reel_remove", reel="R01")
        self.act("sequence_move", id="SQ020", step=-1)
        self.act("reel_move", reel="R02", step=-1)
        self.act("sequence_settings", name="Lab", reel="R02", treatments=["full_cg"])
        reels = Q.overview()["reels"]
        self.assertEqual([(r["name"], [s["id"] for s in r["sequences"]]) for r in reels], [("Reel 2", ["SQ010"]), ("Reel 1", ["SQ020"])])
        self.assertEqual(reels[0]["sequences"][0]["treatments"], ["full_cg"])
        with self.assertRaises(PVError):
            Q.view("../SQ010")

    def test_two_people(self):
        self.sequence()
        self.take_in([10, 12])
        q = Q.view("SQ010")
        rows = q["intake"]["rows"]
        self.act("row_save", rev=q["rev"], edit="E001", row=rows[0]["id"], decision="confirm", number="SH010")
        with self.assertRaisesRegex(PVError, "changed elsewhere"):
            self.act("row_save", rev=q["rev"], edit="E001", row=rows[0]["id"], decision="confirm", number="OTHER")
        self.assertEqual(Q.view("SQ010")["intake"]["rows"][0]["number"], "SH010")
        self.scene("OLD1")
        for i in range(6):
            self.sequence(f"T{i}0")
        done = []

        def join(i):
            try:
                self.act("shot_join", f"T{i}0", shot="OLD1")
                done.append(i)
            except PVError:
                pass
        threads = [threading.Thread(target=join, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(done), 1)

    def test_unreadable_and_changed_movies(self):
        self.sequence()
        bad = self.dir / "bad.mov"
        bad.write_bytes(b"not a movie")
        job = self.act("edit_add", path=str(bad))["job"][1]
        with self.assertRaises(PVError):
            Q.scan_edit(*job[1:])
        e = Q.view("SQ010")["intake"]
        self.assertEqual(e["status"], "failed")
        self.assertIn("bad.mov", e["error"])
        self.act("edit_discard", edit="E001")
        good = movie(self.dir / "good.mp4", [10, 12])
        before = (Path(good).read_bytes(), os.stat(good).st_mtime_ns)
        job = self.act("edit_add", path=good)["job"][1]
        with self.assertRaisesRegex(PVError, "finish or discard"):
            self.act("edit_add", path=good)
        real = Q._ffprobe

        def touched(path, *a):
            if path == good:
                os.utime(good, (1, 1))
            return real(path, *a)
        with mock.patch.object(Q, "_ffprobe", touched), self.assertRaisesRegex(PVError, "changed while"):
            Q.scan_edit(*job[1:])
        self.assertEqual([p.name for p in Path(C.film_dir(), "SQ010", "edits", "E002").iterdir()], [])
        os.utime(good, ns=(before[1], before[1]))
        self.act("edit_retry", edit="E002")
        Q.scan_edit(*job[1:])
        self.assertEqual(len(Q.view("SQ010")["intake"]["rows"]), 2)
        self.assertEqual((Path(good).read_bytes(), os.stat(good).st_mtime_ns), before)          # client file untouched
        for p in (str(self.dir / "none.mov"), "edit.mov", str(self.ws / "pixelverse.toml"), None):
            with self.assertRaises(PVError):
                self.act("edit_add", path=p)

    def test_plates(self):
        self.sequence(treatments=["cleanup"])
        self.take_in([4, 6])
        self.confirm(0, "SH010", given=4)
        self.confirm(1, "SH020")
        s = self.apply()
        self.assertIn("needs a plate without burned-in text", s["SH010"]["warnings"])
        folder = self.dir / "plates"
        folder.mkdir()
        subprocess.run([C.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=24", "-frames:v", "5", "-start_number", "1001",
                        str(folder / "SH010.%04d.png")], check=True)
        (folder / "SH010.1003.png").unlink()
        (folder / "SH0109.1001.png").write_bytes(b"other")

        def plate(path, **more):
            job = self.act("plate_add", uid=s["SH010"]["uid"], path=str(path), clean=True, **more)["job"][1]
            Q.scan_plate(*job[1:])
            return Q.view("SQ010")["shots"][0]
        p = plate(folder / "SH010.1002.png")
        self.assertEqual({k: p["plate"][k] for k in ("count", "first", "last", "missing", "size")},
                         {"count": 4, "first": 1001, "last": 1005, "missing": [1003], "size": [64, 36]})
        self.assertEqual(p["warnings"], ["plate has 1 missing frame(s)"])
        for ext in ("exr", "dpx"):
            subprocess.run([C.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=24", "-frames:v", "4", "-start_number", "990",
                            str(folder / f"P_%05d.{ext}")], check=True)
            r = plate(folder / f"P_00991.{ext}")["plate"]
            self.assertEqual((r["count"], r["first"], r["last"], r["missing_count"], r["size"]), (4, 990, 993, 0, [64, 36]), ext)
        first = p["plate"]["sha256"]
        with open(folder / "SH010.1004.png", "ab") as f:
            f.write(b"x")
        self.assertNotEqual(plate(folder / "SH010.1002.png")["plate"]["sha256"], first)
        with self.assertRaisesRegex(PVError, "burned-in text"):
            self.act("plate_add", uid=s["SH010"]["uid"], path=str(folder / "SH010.1002.png"))
        with self.assertRaisesRegex(PVError, "rough edit"):
            self.act("plate_add", uid=s["SH010"]["uid"], path=str(self.dir / "edit.mp4"), clean=True)
        shutil.copy(self.dir / "edit.mp4", self.dir / "renamed.mp4")
        with self.assertRaisesRegex(PVError, "rough edit"):
            plate(self.dir / "renamed.mp4")
        self.assertEqual(Q.view("SQ010")["shots"][0]["plate"]["id"], "PL04")       # the last good plate stays
        self.assertIn("plate has 3 frames, the shot needs 4", plate(movie(self.dir / "short.mov", [3]))["warnings"])

    def test_status_hash_is_reused_but_gates_read_the_file(self):
        self.released("OLD1")
        blend = Path(C.blend_path("OLD1", "v001"))
        os.utime(blend, (1e9, 1e9))
        self.assertEqual(C.gate_status("OLD1", "v001")["scene"]["state"], "approved")
        with mock.patch.object(C, "sha256_file", side_effect=AssertionError("hashed again")):
            C.quick_sha(str(blend))
        same = blend.read_bytes()[::-1]
        blend.write_bytes(same)
        os.utime(blend, (1e9, 1e9))                            # same size and time: only a full check can see it
        for check in (C.require_released, C.require_scene_approved):
            with self.assertRaises(PVError):
                check("OLD1", "v001")
        with self.assertRaises(PVError):
            C.approve("OLD1", "v001", "scene", "Dir")
        blend.write_bytes(same + b"!")
        self.assertEqual(C.gate_status("OLD1", "v001")["scene"]["state"], "stale_preview")
        blend.write_bytes(same + b"?")                         # rewritten at once with the same size
        os.utime(blend, ns=(time.time_ns(), time.time_ns()))
        self.assertEqual(C.gate_status("OLD1", "v001")["scene_sha256"], C.sha256_file(blend))


class ServerTests(Case):
    def test_through_the_app(self):
        app, srv, url = SV.start(str(self.ws))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(app.jobs.stop)
        base, token = url.split("/?t=")

        def call(path, body=None, tok=token, **head):
            req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                         headers={"X-PV-Token": tok, "Content-Type": "application/json", **head})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.read()

        def post(action, code=200, **body):
            status, raw = call("/api/sequences", {"action": action, "by": "Sup", **body})
            self.assertEqual(status, code, raw)
            return json.loads(raw)
        post("reel_add", name="Reel 1")
        post("sequence_add", reel="R01", id="SQ010")
        look = lambda: json.loads(call("/api/sequence?id=SQ010")[1])
        r = post("edit_add", id="SQ010", rev=look()["rev"], path=movie(self.dir / "e.mp4", [10, 12]))
        self.assertRegex(r["job"], "[0-9a-f]{8}")
        t0 = time.time()
        while look()["intake"]["status"] == "reading" and time.time() - t0 < 60:
            time.sleep(0.2)
        e = look()["intake"]
        self.assertEqual((e["status"], len(e["rows"])), ("draft", 2), e.get("error"))
        self.assertEqual(call("/sequence-frame/SQ010/E001/5")[1][:2], b"\xff\xd8")
        status, part = call("/sequence-media/SQ010/E001", Range="bytes=4-7")
        self.assertEqual((status, part), (206, b"ftyp"))
        for path in ("/sequence-frame/SQ010/E001/5", "/sequence-media/SQ010/E001", "/api/sequence?id=SQ010", "/api/sequences"):
            self.assertEqual(call(path, tok="wrong")[0], 401)
            self.assertEqual(call(path, Host="evil.example")[0], 403)
        for path in ("/sequence-frame/SQ010/E001/999", "/api/sequence?id=..%2FSQ010", "/api/sequence?id=NONE", "/sequence-media/..%2FSQ010/E001"):
            self.assertGreaterEqual(call(path)[0], 400)
        self.assertIn("unknown action", post("__init__", 400, id="SQ010")["error"])
        post("row_save", 400, id="SQ010", rev=1, edit="E001", row=1, decision="skip")


if __name__ == "__main__":
    unittest.main()
