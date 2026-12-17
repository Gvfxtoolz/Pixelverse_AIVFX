"""Verify PixelVerse multilayer EXRs: channels, dtypes, metadata AND pixel values.

Checks (each one is reported PASS / FAIL with the measured number):
  structure   frame count, dimensions, required channels, dtypes, cryptomatte metadata
  geometry    Normal unit length; Depth.Z == distance of Position along camera axis;
              Position re-projected through the saved camera lands on its own pixel
  beauty      Combined == sum of component passes; sum of light groups == Combined
  colour      BaseColor AOV == DiffCol on a diffuse object
  cryptomatte decoded matte coverage sums to 1; named objects occupy sensible pixels;
              Pillar matte pixels sit at the pillar radius in the Position pass
  motion      Vector pass agrees with camera re-projection into the previous frame

usage: python exr_verify.py EXR_DIR --cameras cameras.json [--plan shot_plan.json] [--json out.json]
"""
import argparse
import glob
import json
import os
import re
import struct
import sys

import numpy as np
import OpenEXR

L = "ViewLayer."
REQUIRED = {
    "Combined": ["Combined"], "Depth": ["Depth.Z"], "Normal": ["Normal.X", "Normal.Y", "Normal.Z"],
    "Position": ["Position.X", "Position.Y", "Position.Z"], "Vector": ["Vector.X", "Vector.Y", "Vector.Z", "Vector.W"],
    "DiffCol": ["DiffCol"], "DiffDir": ["DiffDir"], "DiffInd": ["DiffInd"],
    "GlossCol": ["GlossCol"], "GlossDir": ["GlossDir"], "GlossInd": ["GlossInd"],
    "TransCol": ["TransCol"], "TransDir": ["TransDir"], "TransInd": ["TransInd"],
    "Emit": ["Emit"], "Env": ["Env"], "BaseColor": ["BaseColor"],
}
DATA_PASSES_FLOAT32 = ["Depth.Z", "Normal.X", "Position.X", "Vector.X", "CryptoObject00.r", "CryptoMaterial00.r"]


class Report:
    def __init__(self):
        self.items = []

    def add(self, name, ok, detail):
        self.items.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    @property
    def ok(self):
        return all(i["status"] == "PASS" for i in self.items)


def load(path):
    f = OpenEXR.File(path)
    return f.header(), f.channels()


def rgb(ch, name):
    a = ch[L + name].pixels
    return a[..., :3].astype(np.float64) if a.ndim == 3 else None


def xyz(ch, base):
    return np.stack([ch[f"{L}{base}.{c}"].pixels for c in "XYZ"], -1).astype(np.float64)


def cam_project(P, cam, W, H):
    """World points (H,W,3) -> pixel coords (x right, y down) using Blender horizontal sensor fit."""
    M = np.array(cam["matrix_world"], dtype=np.float64)
    inv = np.linalg.inv(M)
    Ph = np.concatenate([P, np.ones(P.shape[:-1] + (1,))], -1)
    Pc = Ph @ inv.T
    z = -Pc[..., 2]
    f = cam["lens"] / cam["sensor_width"] * W
    x = W / 2 + (Pc[..., 0] / z) * f + cam.get("shift_x", 0) * W
    y = H / 2 - (Pc[..., 1] / z) * f - cam.get("shift_y", 0) * W
    return x, y, z


def crypto_decode(hdr, ch, layer="CryptoObject"):
    """Return (names->hash uint32, list of (id uint32 array, coverage array)) ranks."""
    manifest = None
    for k, v in hdr.items():
        if k.startswith("cryptomatte/") and k.endswith("/name") and str(v) == L + layer:
            key = k.split("/")[1]
            manifest = json.loads(str(hdr[f"cryptomatte/{key}/manifest"]))
            assert str(hdr[f"cryptomatte/{key}/conversion"]) == "uint32_to_float32"
            assert str(hdr[f"cryptomatte/{key}/hash"]) == "MurmurHash3_32"
    if manifest is None:
        return None, []
    ranks = []
    i = 0
    while f"{L}{layer}{i:02d}.r" in ch:
        r, g, b, a = (ch[f"{L}{layer}{i:02d}.{c}"].pixels for c in "rgba")
        ranks.append((np.ascontiguousarray(r).view(np.uint32), g.astype(np.float64)))
        ranks.append((np.ascontiguousarray(b).view(np.uint32), a.astype(np.float64)))
        i += 1
    return {k: int(v, 16) for k, v in manifest.items()}, ranks


def matte(names, ranks, name):
    h = np.uint32(names[name])
    m = np.zeros(ranks[0][1].shape)
    for ids, cov in ranks:
        m += np.where(ids == h, cov, 0.0)
    return m


def verify(exr_dir, cameras_path, plan=None, expect_size=None, expect_frames=None, rep=None):
    rep = rep or Report()
    files = sorted(glob.glob(os.path.join(exr_dir, "*.exr")))
    cams = json.load(open(cameras_path))
    frame_of = lambda p: int(re.search(r"_(\d+)\.exr$", p).group(1))
    rep.add("frame count", expect_frames is None or len(files) == expect_frames,
            f"{len(files)} EXR frames" + (f" (expected {expect_frames})" if expect_frames else ""))
    if not files:
        return rep
    summary = {}
    data = {}
    for p in files:
        fr = frame_of(p)
        hdr, ch = load(p)
        data[fr] = (hdr, ch)
        H, W = ch[L + "Depth.Z"].pixels.shape
        if expect_size:
            rep.add(f"f{fr:04d} dimensions", (W, H) == tuple(expect_size), f"{W}x{H}")
        missing = [n for base in REQUIRED.values() for n in base if L + n not in ch]
        rep.add(f"f{fr:04d} required channels", not missing, "all present" if not missing else f"missing {missing}")
        lgs = sorted({k[len(L + "Combined_"):] for k in ch if k.startswith(L + "Combined_")})
        rep.add(f"f{fr:04d} light groups", len(lgs) > 0, f"{lgs}")
        crypt = sorted({re.sub(r"\d+\..*", "", k[len(L):]) for k in ch if k.startswith(L + "Crypto")})
        rep.add(f"f{fr:04d} cryptomatte layers", set(crypt) == {"CryptoAsset", "CryptoMaterial", "CryptoObject"}, f"{crypt}")
        meta = {str(v) for k, v in hdr.items() if k.startswith("cryptomatte/") and k.endswith("/name")}
        rep.add(f"f{fr:04d} cryptomatte metadata", len(meta) == 3, f"{sorted(meta)}")
        bad = [n for n in DATA_PASSES_FLOAT32 if str(ch[L + n].pixels.dtype) != "float32"]
        rep.add(f"f{fr:04d} data passes float32", not bad, "Depth/Normal/Position/Vector/Crypto are float32" if not bad else f"not float32: {bad}")
        rep.add(f"f{fr:04d} compression", True, str(hdr["compression"]))

    # --- per-frame pixel checks
    for fr, (hdr, ch) in data.items():
        if str(fr) not in cams["frames"]:
            rep.add(f"f{fr:04d} camera data", False, "no camera sample saved for this frame")
            continue
        cam = cams["frames"][str(fr)]
        Z = ch[L + "Depth.Z"].pixels.astype(np.float64)
        H, W = Z.shape
        N, P = xyz(ch, "Normal"), xyz(ch, "Position")
        fg = (Z < 1e9) & np.isfinite(Z)
        rep.add(f"f{fr:04d} depth range", fg.any(), f"foreground {fg.mean() * 100:.1f}%  Z {Z[fg].min():.2f}..{Z[fg].max():.2f} m")
        # interior pixels (not on a depth edge): anti-aliased edge pixels blend passes legitimately
        gz = np.maximum(np.abs(np.diff(Z, axis=0, prepend=Z[:1])), np.abs(np.diff(Z, axis=1, prepend=Z[:, :1])))
        for k in (1,):
            gz = np.maximum.reduce([gz, np.roll(gz, 1, 0), np.roll(gz, -1, 0), np.roll(gz, 1, 1), np.roll(gz, -1, 1)])
        inner = fg & (gz < 0.01 * np.maximum(Z, 1e-3))
        ln = np.linalg.norm(N, axis=-1)
        err = np.abs(ln[inner] - 1.0)
        # Averaged (anti-aliased) normals on bumped surfaces are legitimately a little shorter than 1.
        rep.add(f"f{fr:04d} normals ~unit length", np.median(err) < 0.02,
                f"median |len-1| = {np.median(err):.2e}, 99th pct {np.percentile(err, 99):.2e} (bump + pixel filter shorten some)")
        # depth vs position
        M = np.array(cam["matrix_world"])
        fwd = -M[:3, 2]
        loc = M[:3, 3]
        zc = np.einsum("hwc,c->hw", P - loc, fwd)
        e = np.abs(zc[inner] - Z[inner]) / np.maximum(Z[inner], 1e-3)
        rep.add(f"f{fr:04d} Depth.Z == Position along camera axis", np.percentile(e, 99) < 2e-3, f"99th pct rel err {np.percentile(e, 99):.2e}")
        # reprojection
        px, py, _ = cam_project(P, cam, W, H)
        gx, gy = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
        ex, ey = (px - gx)[inner], (py - gy)[inner]
        rep.add(f"f{fr:04d} Position re-projects onto its pixel", np.percentile(np.hypot(ex, ey), 99) < 0.75,
                f"99th pct error {np.percentile(np.hypot(ex, ey), 99):.3f} px, median {np.median(np.hypot(ex, ey)):.3f} px")

        # beauty identity
        comb = ch[L + "Combined"].pixels[..., :3].astype(np.float64)
        rec = (rgb(ch, "DiffCol") * (rgb(ch, "DiffDir") + rgb(ch, "DiffInd")) +
               rgb(ch, "GlossCol") * (rgb(ch, "GlossDir") + rgb(ch, "GlossInd")) +
               rgb(ch, "TransCol") * (rgb(ch, "TransDir") + rgb(ch, "TransInd")) +
               rgb(ch, "Emit") + rgb(ch, "Env"))
        for vn in ("VolumeDir", "VolumeInd"):
            if L + vn in ch:
                rec = rec + rgb(ch, vn)
        lum = comb.mean(-1)
        sel = inner & (lum > 1e-3)
        rel = np.abs(rec - comb).mean(-1)[sel] / lum[sel]
        rep.add(f"f{fr:04d} Combined == sum of component passes", np.median(rel) < 0.01,
                f"median rel err {np.median(rel):.2e}, 95th pct {np.percentile(rel, 95):.2e}")
        lgs = [k for k in ch if k.startswith(L + "Combined_")]
        if lgs:
            s = sum(ch[k].pixels[..., :3].astype(np.float64) for k in lgs)
            rel = np.abs(s - comb).mean(-1)[sel] / lum[sel]
            rep.add(f"f{fr:04d} sum of light groups == Combined", np.median(rel) < 0.01,
                    f"{len(lgs)} groups, median rel err {np.median(rel):.2e}")
            share = {k[len(L + 'Combined_'):]: float(ch[k].pixels[..., :3].mean()) for k in lgs}
            tot = sum(share.values()) or 1
            rep.add(f"f{fr:04d} light-group energy share", True, ", ".join(f"{k} {v / tot * 100:.0f}%" for k, v in sorted(share.items())))

        # cryptomatte
        names, ranks = crypt_cache(hdr, ch)
        if names:
            tot = sum(r[1] for r in ranks)
            d = np.abs(tot - 1.0)[fg]
            rep.add(f"f{fr:04d} cryptomatte coverage sums to 1 (object pixels)", np.percentile(d, 99) < 0.02,
                    f"99th pct |sum-1| = {np.percentile(d, 99):.4f} over {fg.sum()} px; sky pixels carry no object ID by design")
            areas = {n: float(matte(names, ranks, n).mean() * 100) for n in names if not n.startswith("default_")}
            empty = [n for n, a in areas.items() if a <= 0]
            visible = {n: round(a, 2) for n, a in areas.items() if a > 0}
            rep.add(f"f{fr:04d} object mattes decoded", len(visible) >= 3, f"% of frame: {visible}; not visible: {empty}")
            if "Pillar" in names and plan is not None:
                pl = plan.get("layout", {}).get("pillar", {})
                c = pl.get("pos", [-0.8, 0.0, 0.0])
                r_ = pl.get("r", 0.45)
                m = matte(names, ranks, "Pillar") > 0.99
                m &= inner
                if m.sum() > 50:
                    d = np.hypot(P[..., 0] - c[0], P[..., 1] - c[1])[m]
                    rep.add(f"f{fr:04d} Pillar matte sits on the pillar surface", np.percentile(np.abs(d - r_), 95) < 0.01,
                            f"95th pct |radius - {r_}| = {np.percentile(np.abs(d - r_), 95):.4f} m over {m.sum()} px")
                    radial = np.stack([P[..., 0] - c[0], P[..., 1] - c[1], np.zeros_like(Z)], -1)[m]
                    radial /= np.linalg.norm(radial, axis=-1, keepdims=True)
                    nn = N[m] / np.maximum(np.linalg.norm(N[m], axis=-1, keepdims=True), 1e-9)
                    ang = np.degrees(np.arccos(np.clip((radial * nn).sum(-1), -1, 1)))
                    rep.add(f"f{fr:04d} Pillar Normal pass is radial", np.median(ang) < 2.0,
                            f"median angle to analytic radial normal {np.median(ang):.2f} deg, 95th pct {np.percentile(ang, 95):.2f} deg")
            if "Facade" in names:
                m = (matte(names, ranks, "Facade") > 0.99) & inner
                if m.sum() > 50:
                    bc, dc = rgb(ch, "BaseColor")[m], rgb(ch, "DiffCol")[m]
                    ratio = np.median(dc.mean(-1) / np.maximum(bc.mean(-1), 1e-3))
                    corr = np.corrcoef(bc.mean(-1), dc.mean(-1))[0, 1]
                    # DiffCol is the base colour attenuated by the Principled specular layer (energy conservation),
                    # so it should track BaseColor closely but sit a few percent below it.
                    rep.add(f"f{fr:04d} BaseColor AOV tracks DiffCol on Facade", 0.90 <= ratio <= 1.0 and corr > 0.99,
                            f"DiffCol/BaseColor median {ratio:.3f}, correlation {corr:.4f}; BaseColor mean {bc.mean(0).round(3).tolist()}")
                    # facade is a plane at y == facade_y: Position.Y must be constant there
                    ys = P[..., 1][m]
                    rep.add(f"f{fr:04d} Facade plane in Position pass", np.ptp(np.percentile(ys, [1, 99])) < 0.02,
                            f"Position.Y 1..99 pct = {np.percentile(ys, 1):.3f}..{np.percentile(ys, 99):.3f}")

    # --- motion vectors against camera re-projection (needs consecutive frames)
    frs = sorted(data)
    for a, b in zip(frs, frs[1:]):
        if b != a + 1 or str(a) not in cams["frames"]:
            continue
        hdr, ch = data[b]
        Z = ch[L + "Depth.Z"].pixels.astype(np.float64)
        H, W = Z.shape
        P = xyz(ch, "Position")
        names, ranks = crypt_cache(hdr, ch)
        static = np.zeros_like(Z, dtype=bool)
        for n in ("Facade", "Ground"):
            if names and n in names:
                static |= matte(names, ranks, n) > 0.99
        gz = np.maximum(np.abs(np.diff(Z, axis=0, prepend=Z[:1])), np.abs(np.diff(Z, axis=1, prepend=Z[:, :1])))
        static &= (Z < 1e9) & (gz < 0.01 * np.maximum(Z, 1e-3))
        if static.sum() < 100:
            continue
        pxa, pya, _ = cam_project(P, cams["frames"][str(a)], W, H)
        pxb, pyb, _ = cam_project(P, cams["frames"][str(b)], W, H)
        v = {c: ch[L + f"Vector.{c}"].pixels.astype(np.float64) for c in "XYZW"}
        # Convention measured on Blender 4.5.17 and re-tested on every run (pixels, x right, y up):
        #   Vector.XY = -(current - previous) = previous - current      (backward offset)
        #   Vector.ZW = -(next - current)     = current - next
        ex, ey = -(pxb - pxa), (pyb - pya)        # projected y is down; (pyb-pya) down == (prev-cur) up
        err = np.hypot(v["X"] - ex, v["Y"] - ey)[static]
        mot = np.hypot(pxb - pxa, pyb - pya)[static]
        rep.add(f"f{b:04d} Vector.XY == -(current - previous) displacement", np.median(err) < 0.1,
                f"median err {np.median(err):.4f} px; mean |motion| {mot.mean():.2f} px, max {mot.max():.2f} px")
        if str(b + 1) in cams["frames"]:
            pxn, pyn, _ = cam_project(P, cams["frames"][str(b + 1)], W, H)
            err2 = np.hypot(v["Z"] - (pxb - pxn), v["W"] - (pyn - pyb))[static]
            rep.add(f"f{b:04d} Vector.ZW == -(next - current) displacement", np.median(err2) < 0.1,
                    f"median err {np.median(err2):.4f} px")
    return rep


_cc = {}


def crypt_cache(hdr, ch):
    key = id(ch)
    if key not in _cc:
        _cc.clear()
        _cc[key] = crypto_decode(hdr, ch)
    return _cc[key]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exr_dir")
    ap.add_argument("--cameras", required=True)
    ap.add_argument("--plan", default="")
    ap.add_argument("--size", default="")
    ap.add_argument("--frames", type=int, default=None)
    ap.add_argument("--json", default="")
    ns = ap.parse_args()
    plan = json.load(open(ns.plan)) if ns.plan else None
    size = tuple(int(x) for x in ns.size.lower().split("x")) if ns.size else None
    rep = verify(ns.exr_dir, ns.cameras, plan, size, ns.frames)
    if ns.json:
        json.dump({"ok": rep.ok, "checks": rep.items}, open(ns.json, "w"), indent=2)
    print("OVERALL:", "PASS" if rep.ok else "FAIL")
    sys.exit(0 if rep.ok else 1)
