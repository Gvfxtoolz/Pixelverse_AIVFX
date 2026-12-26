"""Before and after: the right frame at every cut, and original frames that equal their source. Generated pictures only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request

from test_reels import Case, level, movie
import pvcore as C
from pvcore import PVError
from studio import review as V
from studio import sequences as Q
from studio import server as SV


def rgb(source, vf="null"):
    """Every pixel of a picture or movie as FFmpeg reads it."""
    data = isinstance(source, bytes)
    return subprocess.run([C.ffmpeg(), "-v", "error", "-i", "-" if data else str(source), "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          input=source if data else None, capture_output=True, check=True).stdout


def stills(pattern, first, greys, size="64x36", fmt="rgb24"):
    """Numbered pictures, each one flat grey."""
    w, h = map(int, size.split("x"))
    Path(pattern).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([C.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-r", "24", "-i", "-", "-start_number", str(first), "-pix_fmt", fmt,
                    str(pattern)], input=b"".join(bytes([g]) * (w * h * 3) for g in greys), check=True)


def greys(path):
    """The grey at the middle of the upper and the lower half of every preview frame."""
    strip = rgb(path, "crop=960:2:0:1086,scale=16:1:flags=neighbor")
    codes = [sum((strip[i * 48 + b * 3] > 127) << (15 - b) for b in range(16)) for i in range(len(strip) // 48)]
    lead = V._lead(24)                                           # every frame carries its own number, after the run-in
    assert codes == [32768 + k for k in range(lead)] + list(range(len(codes) - lead)), (path, codes)
    up, low = (rgb(path, f"crop=2:2:480:{y}") for y in (270, 810))
    return [(up[i], low[i]) for i in range(lead * 12, len(up), 12)]


class ReviewTests(Case):
    def made(self, shot, tones, kind="look", ver="v001", lid=None, size="32x18"):
        """A look or blockout as the pipeline leaves it: separate frames, a movie and a record."""
        lid = lid or f"{ver}-look001"
        d = Path(C.ver_dir(shot, ver), *(("look", lid) if kind == "look" else ("blockout",)))
        stills(d / "frames" / "%04d.png", 1, tones, size)
        (d / "m.mp4").write_bytes(f"{kind} {lid}".encode())
        rec = {"scene_sha256": C.live_sha(shot, ver), "movie": (d / "m.mp4").relative_to(C.shot_dir(shot)).as_posix(), "movie_sha256": C.sha256_file(d / "m.mp4"),
               "frames": len(tones), "size": [int(x) for x in size.split("x")], "time": lid, "fps": 24}
        with C.Tx(shot) as st:
            if kind == "look":
                st["looks"][lid] = dict(rec, id=lid, version=ver, settings={})
            else:
                st["blockouts"][ver] = rec

    def edit(self, lengths, numbers):
        self.sequence()
        self.take_in(lengths)
        for i, n in enumerate(numbers):
            self.confirm(i, n)
        return self.apply()

    def plate(self, uid, path):
        Q.scan_plate(*self.act("plate_add", uid=uid, path=str(path), clean=True)["job"][1][1:])

    def built(self, a, b):
        V.build("SQ010", a, b)
        v = V.view("SQ010", a, b)
        self.assertEqual({s["preview"]["state"] for s in v["shots"]}, {"ready"})
        return v, [greys(Path(V.folder("SQ010"), s["preview"]["name"] + ".mp4")) for s in v["shots"]]

    def near(self, got, want):
        self.assertEqual(len(got), len(want))
        for i, (g, w) in enumerate(zip(got, want)):
            self.assertTrue(all(abs(x - y) <= 3 for x, y in zip(g, w)), f"frame {i}: {g}, expected {w}")

    def test_every_cut_and_frame(self):
        self.edit([5, 3, 4], ["SH010", "SH020", "SH030"])
        for shot, n in (("SH010", 5), ("SH030", 4)):
            self.scene(shot)
            self.made(shot, [40 + 20 * i for i in range(n)])
        v, got = self.built("edit", "look")
        self.assertEqual([(s["number"], s["start"], s["count"]) for s in v["shots"]], [("SH010", 0, 5), ("SH020", 5, 3), ("SH030", 8, 4)])
        self.assertEqual((v["frames"], v["fps"]), (12, [24, 1]))
        self.near(got[0], [(level(0), 40 + 20 * i) for i in range(5)])
        self.near(got[1], [(level(1), 0)] * 3)
        self.near(got[2], [(level(2), 40 + 20 * i) for i in range(4)])
        self.assertIn("no scene yet", v["shots"][1]["b"]["why"])

    def test_split_shot_and_reordered_edit(self):
        self.sequence()
        self.take_in([3, 4, 2])
        self.confirm(0, "SH010", split=True)
        self.confirm(1, "SH020")
        self.confirm(2, "SH010", split=True)
        self.apply()
        _, got = self.built("edit", "blockout")
        self.near(got[0], [(level(0), 0)] * 3 + [(level(2), 0)] * 2)
        self.near(got[1], [(level(1), 0)] * 4)

    def test_plate_with_extra_frames(self):
        uid = self.edit([4], ["SH010"])["SH010"]["uid"]
        stills(self.dir / "p" / "A 100%.%04d.png".replace("0%.", "0%%."), 1001, [20 * i for i in range(10)])
        self.assertTrue((self.dir / "p" / "A 100%.1001.png").exists())
        self.plate(uid, self.dir / "p" / "A 100%.1001.png")
        a = V.view("SQ010", "plate", "blockout")["shots"][0]["a"]
        self.assertEqual((a["state"], a["plate"]["first"], a["plate"]["last"], a["plate"]["start"]), ("gap", 1001, 1010, None))
        for bad in (1000, 1011, "1003", None, True):
            with self.assertRaises(PVError):
                self.act("plate_start", uid=uid, plate="PL01", frame=bad)
        with self.assertRaisesRegex(PVError, "not the one"):
            self.act("plate_start", uid=uid, plate="PL09", frame=1003)
        self.act("plate_start", uid=uid, plate="PL01", frame=1003)
        v, got = self.built("plate", "blockout")
        self.near(got[0], [(40 + 20 * i, 0) for i in range(4)])
        self.assertEqual(v["shots"][0]["a"]["notes"], [])
        png, _ = V.pixel("SQ010", uid, "plate", 2, v["shots"][0]["a"]["id"])
        self.assertEqual(rgb(png)[0], 80)
        self.act("plate_start", uid=uid, plate="PL01", frame=1009)
        a = V.view("SQ010", "plate", "blockout")["shots"][0]["a"]
        self.assertEqual((a["have"], a["notes"]), (2, ["has 2 frames, the shot needs 4"]))
        self.act("frames_confirm", uid=uid, count=3)                            # another length: the start has to be given again
        self.assertEqual(V.view("SQ010", "plate", "blockout")["shots"][0]["a"]["state"], "gap")

    def test_missing_and_uneven_plate_frames(self):
        uid = self.edit([6], ["SH010"])["SH010"]["uid"]
        stills(self.dir / "p" / "x%d.png", 97, [30, 60, 90, 120, 150, 180])     # 97 to 102: the name gets longer
        (self.dir / "p" / "x98.png").unlink()
        self.plate(uid, self.dir / "p" / "x97.png")
        v, got = self.built("plate", "blockout")
        self.near(got[0], [(30, 0), (0, 0), (90, 0), (120, 0), (150, 0), (180, 0)])
        a = v["shots"][0]["a"]
        self.assertEqual((a["holes"], a["notes"]), ([1], ["1 missing frame(s)"]))
        with self.assertRaisesRegex(PVError, "no picture"):
            V.pixel("SQ010", uid, "plate", 1, a["id"])
        (self.dir / "p" / "x99.png").write_bytes(b"changed")
        self.assertIn("after it was registered", V.view("SQ010", "plate", "blockout")["shots"][0]["a"]["why"])
        with self.assertRaisesRegex(PVError, "changed after the page"):
            V.pixel("SQ010", uid, "plate", 0, a["id"])

    def test_swapped_plate_frames_are_noticed(self):
        """Same names, count and sizes, but other pictures under them."""
        uid = self.edit([4], ["SH010"])["SH010"]["uid"]
        d = self.dir / "p"
        stills(d / "x%d.dpx", 1, [30, 60, 90, 120])
        for i in range(1, 5):                                                     # as if delivered one after the other
            os.utime(d / f"x{i}.dpx", ns=(i * 10 ** 15, i * 10 ** 15))
        self.plate(uid, d / "x1.dpx")
        a = V.view("SQ010", "plate", "blockout")["shots"][0]["a"]
        self.assertEqual((a["state"], len({p.stat().st_size for p in d.iterdir()})), ("ok", 1))
        (d / "x1.dpx").rename(d / "t")
        (d / "x4.dpx").rename(d / "x1.dpx")
        (d / "t").rename(d / "x4.dpx")
        self.assertIn("register it again", V.view("SQ010", "plate", "blockout")["shots"][0]["a"]["why"])
        for p, k in ((d / "x1.dpx", "x1.dpx"), (d / "x4.dpx", "x4.dpx")):              # files with equal times: the page cannot tell, but nothing wrong is shown
            t = json.loads(Path(Q.plate_list("SQ010", uid, "PL01")).read_text())[k][1]
            os.utime(p, ns=(t, t))
        self.assertEqual(V.view("SQ010", "plate", "blockout")["shots"][0]["a"]["state"], "ok")
        with self.assertRaisesRegex(PVError, "x1.dpx is not the file"):
            V.pixel("SQ010", uid, "plate", 0, a["id"])
        with self.assertRaises(PVError):
            V.build("SQ010", "plate", "blockout")
        self.assertIn("not the file", V.view("SQ010", "plate", "blockout")["shots"][0]["preview"]["error"])

    def test_blockout_frames(self):
        uid = self.edit([3], ["SH010"])["SH010"]["uid"]
        self.scene("SH010")
        self.made("SH010", [50, 100, 150], "blockout")
        v, got = self.built("edit", "blockout")
        self.near(got[0], [(level(0), 50), (level(0), 100), (level(0), 150)])
        self.assertEqual(rgb(V.pixel("SQ010", uid, "blockout", 2, v["shots"][0]["b"]["id"])[0])[0], 150)

    def test_original_frames_equal_the_source(self):
        """Every pixel of moving, detailed pictures, from each kind of source."""
        src = str(self.dir / "clip.mov")
        subprocess.run([C.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24000/1001:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "48", "-bf", "3", src], check=True)
        self.sequence()
        Q.scan_edit(*self.act("edit_add", path=src)["job"][1][1:])
        e = Q.view("SQ010")["intake"]
        self.assertEqual(len(e["rows"]), 1)
        self.act("cut_split", edit="E001", row=e["rows"][0]["id"], frame=20)
        self.confirm(0, "SH010")
        self.confirm(1, "SH020")
        s = self.apply()
        v = V.view("SQ010", "edit", "blockout")
        self.assertEqual(v["fps"], [24000, 1001])
        whole, size = rgb(src, "scale=in_color_matrix=bt709"), 1280 * 720 * 3
        frames = len(whole) // size
        at = {x["number"]: x for x in v["shots"]}
        for number, i, real in (("SH010", 0, 0), ("SH010", 19, 19), ("SH020", 0, 20), ("SH020", frames - 21, frames - 1)):
            png, kind = V.pixel("SQ010", s[number]["uid"], "edit", i, at[number]["a"]["id"])
            self.assertEqual(kind, "image/png")
            self.assertTrue(rgb(png) == whole[real * size:(real + 1) * size], (number, i))
        # numbered files: PNG as it is, DPX and EXR read by FFmpeg
        for ext in ("png", "dpx", "exr"):
            (self.dir / ext).mkdir()
            subprocess.run([C.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24", "-frames:v", "20", "-start_number", "5", str(self.dir / ext / f"q_%03d.{ext}")], check=True)
            self.plate(s["SH010"]["uid"], self.dir / ext / f"q_007.{ext}")
            a = V.view("SQ010", "plate", "blockout")["shots"][0]["a"]
            png, _ = V.pixel("SQ010", s["SH010"]["uid"], "plate", 3, a["id"])
            real = self.dir / ext / f"q_008.{ext}"
            if ext == "exr":
                self.assertIn("plain sRGB curve", " ".join(a["notes"]))
                stored = subprocess.run([C.ffmpeg(), "-v", "error", "-i", str(real), "-f", "rawvideo", "-pix_fmt", "gbrpf32le", "-"], capture_output=True, check=True).stdout
                import array
                green, seen = array.array("f", stored[:320 * 180 * 4]), rgb(png)
                for k in range(0, 320 * 180, 997):
                    x = min(1, max(0, green[k]))
                    want = 255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)
                    self.assertLessEqual(abs(seen[k * 3 + 1] - want), 1)
            else:
                self.assertTrue(rgb(png) == rgb(real), ext)
                if ext == "png":
                    self.assertEqual(png, real.read_bytes())

    def test_movie_plates_with_sound_and_a_late_start(self):
        uid = self.edit([4], ["SH010"])["SH010"]["uid"]
        size = 320 * 180 * 3
        for i, (name, more) in enumerate((("a.mov", []), ("b.mkv", ["-output_ts_offset", "3.5"]), ("c.mxf", ["-c:v", "mpeg2video", "-q:v", "2", "-ar", "48000"]))):
            src = str(self.dir / name)
            codec = [] if "-c:v" in more else ["-c:v", "libx264", "-g", "30", "-bf", "2", "-c:a", "aac"]
            subprocess.run([C.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=1.6", "-f", "lavfi", "-i", "sine=d=1.6", "-pix_fmt", "yuv420p", *codec, *more, src], check=True)
            self.plate(uid, src)
            self.act("plate_start", uid=uid, plate=f"PL{i + 1:02d}", frame=30)
            a, whole = V.view("SQ010", "plate", "blockout")["shots"][0]["a"], rgb(src)
            for k in (0, 3):
                png, _ = V.pixel("SQ010", uid, "plate", k, a["id"])
                self.assertTrue(rgb(png) == whole[(29 + k) * size:(30 + k) * size], (name, k))

    def test_movie_plate_with_uneven_timing(self):
        """Times do not name frames here, so frames are counted from the start."""
        uid = self.edit([4], ["SH010"])["SH010"]["uid"]
        src = str(self.dir / "vfr.mkv")
        raw = b"".join(bytes([20 + 25 * i]) * (64 * 36 * 3) for i in range(8))
        subprocess.run([C.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x36", "-r", "24", "-i", "-", "-vf", "setpts='if(lt(N,4),N,N*3)/(24*TB)'",
                        "-fps_mode", "vfr", "-c:v", "ffv1", src], input=raw, check=True)
        self.plate(uid, src)
        self.act("plate_start", uid=uid, plate="PL01", frame=4)
        v, got = self.built("plate", "blockout")
        self.near(got[0], [(20 + 25 * i, 0) for i in (3, 4, 5, 6)])
        self.assertAlmostEqual(rgb(V.pixel("SQ010", uid, "plate", 2, v["shots"][0]["a"]["id"])[0])[0], 145, delta=2)

    def test_newest_approved_outdated_and_changed(self):
        uid = self.edit([3], ["SH010"])["SH010"]["uid"]
        self.released("SH010")
        self.made("SH010", [100] * 3, lid="v001-look002")
        shot = V.view("SQ010", "approved", "look")["shots"][0]
        self.assertEqual(shot["b"]["label"], "v001-look002")
        self.assertIn("separate frames are missing", shot["a"]["why"])            # the approved stand-in has no frames of its own
        C.approve("SH010", "v001", "look", "Dir", look_id="v001-look002")
        self.made("SH010", [150] * 4, lid="v001-look003")
        shot = V.view("SQ010", "approved", "look")["shots"][0]
        self.assertEqual((shot["a"]["label"], shot["b"]["label"]), ("v001-look002, approved by Dir", "v001-look003"))
        self.assertEqual(shot["b"]["notes"], ["has 4 frames, only the shot's 3 are shown"])
        _, got = self.built("approved", "look")
        self.near(got[0], [(100, 150)] * 3)
        seen = shot["b"]["id"]
        Path(C.blend_path("SH010", "v001")).write_bytes(b"another scene")
        shot = V.view("SQ010", "approved", "look")["shots"][0]
        self.assertEqual(shot["a"]["state"], "gap")
        self.assertIn("outdated: the scene changed after this look", shot["b"]["notes"])
        Path(C.ver_dir("SH010", "v001"), "look", "v001-look003", "m.mp4").write_bytes(b"other")
        self.assertIn("changed or is missing", V.view("SQ010", "approved", "look")["shots"][0]["b"]["why"])
        with self.assertRaisesRegex(PVError, "changed after the page"):
            V.pixel("SQ010", uid, "look", 0, seen)

    def test_one_change_rebuilds_one_preview(self):
        self.edit([3, 3, 3], ["SH010", "SH020", "SH030"])
        for shot in ("SH010", "SH020"):
            self.scene(shot)
            self.made(shot, [90] * 3)
        before = {s["number"]: s["preview"]["name"] for s in self.built("edit", "look")[0]["shots"]}
        self.made("SH020", [120] * 3, lid="v001-look002")
        states = {s["number"]: s["preview"]["state"] for s in V.view("SQ010", "edit", "look")["shots"]}
        self.assertEqual(states, {"SH010": "ready", "SH020": "missing", "SH030": "ready"})
        with mock.patch.object(V, "_build", side_effect=V._build) as made:
            V.build("SQ010", "edit", "look")
            self.assertEqual(made.call_count, 1)
        left = {p.name for p in Path(V.folder("SQ010")).iterdir()}
        self.assertNotIn(before["SH020"] + ".mp4", left)
        self.assertEqual(len(left), 6)                                            # a movie and a still for each shot, nothing half made
        self.assertEqual(json.loads(Path(C.film_dir(), "SQ010", "sequence.json").read_text())["rev"], Q.view("SQ010")["rev"])

    def test_unreadable_picture_stops_only_its_shot(self):
        self.edit([3, 3], ["SH010", "SH020"])
        for shot in ("SH010", "SH020"):
            self.scene(shot)
            self.made(shot, [90] * 3)
        Path(C.ver_dir("SH010", "v001"), "look", "v001-look001", "frames", "0002.png").write_bytes(b"broken")
        with self.assertRaisesRegex(PVError, "SH010"):
            V.build("SQ010", "edit", "look")
        one, two = (s["preview"] for s in V.view("SQ010", "edit", "look")["shots"])
        self.assertEqual((one["state"], two["state"]), ("failed", "ready"))
        self.assertTrue(one["error"])
        self.assertFalse([p for p in Path(V.folder("SQ010")).iterdir() if ".partial" in p.name])

    def test_only_looking(self):
        """Opening the page and making previews leaves every record and client file as it was."""
        s = self.edit([3], ["SH010"])
        self.released("SH010")
        stills(self.dir / "p" / "a%04d.png", 1, [50] * 3)
        self.plate(s["SH010"]["uid"], self.dir / "p" / "a0001.png")
        review = Path(V.folder("SQ010"))
        files = lambda: {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for p in self.dir.rglob("*") if p.is_file() and review not in p.parents}
        before = files()
        V.view("SQ010")
        V.build("SQ010", "plate", "edit")
        self.assertEqual(files(), before)

    def test_sixty_shots(self):
        self.edit([3] * 60, [f"SH{i:03d}" for i in range(60)])
        v, got = self.built("edit", "blockout")
        self.assertEqual([s["start"] for s in v["shots"]], list(range(0, 180, 3)))
        for i, g in enumerate(got):
            self.near(g, [(level(i), 0)] * 3)

    def test_through_the_app(self):
        uid = self.edit([4], ["SH010"])["SH010"]["uid"]
        app, srv, url = SV.start(str(self.ws))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(app.jobs.stop)
        base, token = url.split("/?t=")

        def call(path, body=None, tok=token, **head):
            req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers={"X-PV-Token": tok, "Content-Type": "application/json", **head})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read(), r.headers["Content-Type"]
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.read(), ""
        look = lambda: json.loads(call("/api/review?id=SQ010")[1])
        v = look()
        self.assertEqual((v["a"], v["b"], v["shots"][0]["preview"]["state"]), ("edit", "blockout", "missing"))
        self.assertNotIn("_src", json.dumps(v))
        self.assertEqual(call("/api/review/build", {"id": "SQ010", "a": v["a"], "b": v["b"]})[0], 200)
        t0 = time.time()
        while look()["shots"][0]["preview"]["state"] != "ready" and time.time() - t0 < 60:
            time.sleep(0.2)
        s = look()["shots"][0]
        clip, pic = f"/sequence-review/SQ010/{s['preview']['name']}.mp4", f"/sequence-pixel/SQ010/{uid}/edit/3?v={s['a']['id']}"
        self.assertEqual(call(clip, Range="bytes=4-7")[:2], (206, b"ftyp"))
        status, png, kind = call(pic)
        self.assertEqual((status, png[1:4], kind), (200, b"PNG", "image/png"))
        for path in (clip, pic, "/api/review?id=SQ010"):
            self.assertEqual(call(path, tok="wrong")[0], 401)
            self.assertEqual(call(path, Host="evil.example")[0], 403)
        for path in ("/sequence-review/SQ010/sequence.json", "/sequence-review/SQ010/..%2Fsequence.json", "/sequence-review/..%2Fx/" + s["preview"]["name"] + ".mp4", "/api/review?id=SQ010&a=secret",
                     "/api/review?id=NONE", pic.replace("/3?", "/4?"), pic.replace("/edit/", "/film/"), pic.split("?")[0], pic[:-3] + "000"):
            self.assertGreaterEqual(call(path)[0], 400, path)
        self.assertEqual(call("/api/review/build", {"id": "SQ010", "a": "edit", "b": "--help"})[0], 400)


if __name__ == "__main__":
    unittest.main()
