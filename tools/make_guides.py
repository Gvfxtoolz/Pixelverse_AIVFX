"""AI-ready guides from the original EXRs. The EXRs are only ever read.

Outputs in <out>/ (all frames padded to 4n+1 by repeating the last frame, as Wan requires):
  guide_depth.mp4    fixed shot-level inverse-depth map, near = white, background = black
  guide_normal.mp4   camera-space normals, RGB = n * 0.5 + 0.5 (x right, y up, z toward camera)
  guide_mask.mp4     white = AI may regenerate, black = keep CG pixel (protected Cryptomatte objects)
  guide_beauty.mp4   display-referred beauty (see colour conversion in guides.json)
  depth16/NNNN.png   16-bit depth guide at full EXR resolution (for other conditioners)
  guides.json        every mapping and conversion used, plus SHA-256 of each source EXR

Videos are lossless (libx264rgb, qp 0) so the values ComfyUI reads equal the values written here.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exr_verify as V  # noqa: E402

L = V.L


def srgb_oetf(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def srgb_eotf(y):
    y = np.clip(y, 0.0, 1.0)
    return np.where(y <= 0.04045, y / 12.92, np.power((y + 0.055) / 1.055, 2.4))


def aces_fit(x):
    """Narkowicz ACES filmic fit: scene-linear (already exposed) -> display-linear 0..1."""
    x = np.maximum(x, 0.0)
    return np.clip((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0)


_LUT_X = np.concatenate([np.linspace(0, 1, 2048, endpoint=False), np.linspace(1, 64, 8192)])
_LUT_Y = aces_fit(_LUT_X)


def to_display(lin, exposure=0.0, tonemap="aces_fit"):
    """scene-linear Rec.709 -> display-referred sRGB 0..1 (the conversion recorded in guides.json)."""
    x = lin * (2.0 ** exposure)
    return srgb_oetf(aces_fit(x) if tonemap == "aces_fit" else x)


def from_display(y, exposure=0.0, tonemap="aces_fit"):
    """Inverse of to_display (numerical for the filmic curve). Highlights above ~64 are not recoverable."""
    lin = srgb_eotf(y)
    if tonemap == "aces_fit":
        lin = np.interp(lin, _LUT_Y, _LUT_X)
    return lin / (2.0 ** exposure)


def fit_depth_range(exr_files, margin=(0.9, 1.1)):
    """Shot-level near/far from ALL frames, so the mapping never changes inside a shot."""
    lo, hi = np.inf, 0.0
    for p in exr_files:
        _, ch = V.load(p)
        z = ch[L + "Depth.Z"].pixels.astype(np.float64)
        z = z[(z < 1e9) & np.isfinite(z) & (z > 0)]
        if z.size:
            lo, hi = min(lo, np.percentile(z, 0.5)), max(hi, np.percentile(z, 99.9))
    return float(max(lo * margin[0], 0.05)), float(hi * margin[1])


def depth_to_guide(z, near, far):
    """Inverse depth, linear in 1/z between 1/far and 1/near. Sky/background -> 0."""
    fg = (z < 1e9) & np.isfinite(z) & (z > 0)
    d = np.zeros_like(z, dtype=np.float32)
    inv = 1.0 / np.maximum(z[fg], 1e-6)
    d[fg] = np.clip((inv - 1.0 / far) / (1.0 / near - 1.0 / far), 0.0, 1.0)
    return d


def resize_f(a, w, h, mode=Image.BILINEAR):
    """float32 HxW or HxWxC -> resized float32 (per channel, anti-aliased)."""
    if a.ndim == 2:
        return np.asarray(Image.fromarray(a.astype(np.float32), "F").resize((w, h), mode), dtype=np.float32)
    return np.stack([resize_f(a[..., c], w, h, mode) for c in range(a.shape[-1])], -1)


class VideoWriter:
    def __init__(self, path, w, h, fps, ffmpeg="ffmpeg", lossless=True):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        enc = ["-c:v", "libx264rgb", "-qp", "0", "-pix_fmt", "rgb24"] if lossless else \
              ["-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p"]
        self.p = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                                   "-r", str(fps), "-i", "-", *enc, "-movflags", "+faststart", path], stdin=subprocess.PIPE)
        self.n = 0

    def write(self, rgb01):
        self.p.stdin.write((np.clip(rgb01, 0, 1) * 255.0 + 0.5).astype(np.uint8).tobytes())
        self.n += 1

    def close(self):
        self.p.stdin.close()
        if self.p.wait() != 0:
            raise RuntimeError("ffmpeg failed while writing a guide video")


def pad4n1(n):
    return n if (n - 1) % 4 == 0 else n + (4 - (n - 1) % 4)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build(exr_dir, cameras_path, out_dir, ai_w, ai_h, fps, near=None, far=None, exposure=0.0,
          protect=(), ffmpeg="ffmpeg", write_depth16=True, tonemap="aces_fit"):
    files = sorted(glob.glob(os.path.join(exr_dir, "*.exr")))
    if not files:
        raise SystemExit(f"no EXR frames in {exr_dir}")
    cams = json.load(open(cameras_path))
    if near is None or far is None:
        near, far = fit_depth_range(files)
        fitted = True
    else:
        fitted = False
    n_in = len(files)
    n_out = pad4n1(n_in)
    vw = {k: VideoWriter(os.path.join(out_dir, f"guide_{k}.mp4"), ai_w, ai_h, fps, ffmpeg) for k in ("depth", "normal", "mask", "beauty")}
    if write_depth16:
        os.makedirs(os.path.join(out_dir, "depth16"), exist_ok=True)
    last = {}
    stats = []
    clipped = []
    for i, p in enumerate(files):
        fr = int(re.search(r"_(\d+)\.exr$", p).group(1))
        hdr, ch = V.load(p)
        z = ch[L + "Depth.Z"].pixels.astype(np.float64)
        H, W = z.shape
        d = depth_to_guide(z, near, far)
        if write_depth16:
            Image.fromarray((d * 65535 + 0.5).astype(np.uint16)).save(os.path.join(out_dir, "depth16", f"{fr:04d}.png"))
        M = np.array(cams["frames"][str(fr)]["matrix_world"])[:3, :3]
        n = V.xyz(ch, "Normal")
        ncam = n @ M  # == (M^T n) per pixel: world -> camera axes
        ncam /= np.maximum(np.linalg.norm(ncam, axis=-1, keepdims=True), 1e-9)
        nrgb = np.where((z < 1e9)[..., None], ncam * 0.5 + 0.5, 0.5)
        mask = np.ones((H, W), np.float32)
        if protect:
            names, ranks = V.crypto_decode(hdr, ch)
            for nm in protect:
                if names and nm in names:
                    mask = np.minimum(mask, 1.0 - np.clip(V.matte(names, ranks, nm), 0, 1).astype(np.float32))
        lin = ch[L + "Combined"].pixels[..., :3].astype(np.float64)
        clipped.append(float((lin.max(-1) * (2.0 ** exposure) > 4.0).mean()))  # beyond what 8-bit can round-trip
        beauty = to_display(lin, exposure, tonemap)
        frames = {
            "depth": np.repeat(resize_f(d, ai_w, ai_h)[..., None], 3, -1),
            "normal": resize_f(nrgb.astype(np.float32), ai_w, ai_h),
            "mask": np.repeat((resize_f(mask, ai_w, ai_h) > 0.5).astype(np.float32)[..., None], 3, -1),
            "beauty": resize_f(beauty.astype(np.float32), ai_w, ai_h, Image.LANCZOS),
        }
        for k, im in frames.items():
            vw[k].write(im)
        last = frames
        stats.append({"frame": fr, "exr": os.path.basename(p), "sha256": sha256(p)})
    for _ in range(n_out - n_in):
        for k, im in last.items():
            vw[k].write(im)
    for w in vw.values():
        w.close()
    man = {
        "source_exr_dir": os.path.abspath(exr_dir), "frames_in": n_in, "frames_out": n_out, "pad_frames": n_out - n_in,
        "padding": "last frame repeated; drop the extra frames after generation (ImageFromBatch length = frames_in)",
        "ai_size": [ai_w, ai_h], "exr_size": [W, H], "fps": fps,
        "resize": "anti-aliased resize of the full EXR frame to the AI size; aspect error "
                  f"{abs((ai_w / ai_h) / (W / H) - 1) * 100:.2f}% (squash, no crop; invert it when returning to {W}x{H} aspect)",
        "depth": {"formula": "g = clip((1/z - 1/far) / (1/near - 1/far), 0, 1); background = 0; z = Depth.Z metres",
                  "near_m": near, "far_m": far, "fitted_from_all_frames": fitted, "write_depth16": write_depth16},
        "normal": {"space": "camera", "encoding": "rgb = n * 0.5 + 0.5; x right, y up, z toward camera; background = (0.5,0.5,0.5)"},
        "mask": {"white": "AI may regenerate", "black": "protected CG pixel", "protect_mattes": list(protect),
                 "binarised_at": 0.5},
        "colour": {"beauty_in": "Combined RGB, scene-linear Rec.709 (Blender working space)",
                   "to_display": (f"x * 2^{exposure}, then " + ("ACES filmic fit (Narkowicz 2016), then " if tonemap == "aces_fit" else "hard clip, then ")
                                  + "sRGB OETF (IEC 61966-2-1), 8-bit"),
                   "return_to_comp": "sRGB EOTF, then numerical inverse of the filmic curve (make_guides.from_display), then / 2^exposure -> "
                                     "scene-linear estimate. AI pixels are display-referred, so they are comp *looks*, "
                                     "not physically recombinable with the light passes",
                   "tonemap": tonemap,
                   "data_passes": "Depth, Normal, Position, Vector, Cryptomatte are never colour-transformed"},
        "beauty_overexposed_pct": {"mean": round(100 * float(np.mean(clipped)), 2), "max": round(100 * float(np.max(clipped)), 2),
                                   "meaning": "pixels brighter than 4x display white after exposure (not recoverable from 8-bit)",
                                   "warning": ("more than 1% of pixels are far above display white; lower --exposure "
                                               "or fix the lighting before judging the AI result") if np.mean(clipped) > 0.01 else None},
        "video": "libx264rgb qp 0 (lossless, RGB, no matrix conversion)",
        "frames": stats,
    }
    with open(os.path.join(out_dir, "guides.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=2)
    return man


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exr_dir")
    ap.add_argument("--cameras", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ai-size", default="848x480")
    ap.add_argument("--fps", type=float, default=24)
    ap.add_argument("--near", type=float)
    ap.add_argument("--far", type=float)
    ap.add_argument("--exposure", type=float, default=0.0)
    ap.add_argument("--tonemap", default="aces_fit", choices=["aces_fit", "srgb_clip"])
    ap.add_argument("--protect", default="")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ns = ap.parse_args()
    w, h = (int(x) for x in ns.ai_size.lower().split("x"))
    m = build(ns.exr_dir, ns.cameras, ns.out, w, h, ns.fps, ns.near, ns.far, ns.exposure,
              [s for s in ns.protect.split(",") if s], ns.ffmpeg, tonemap=ns.tonemap)
    print(json.dumps({k: m[k] for k in ("frames_in", "frames_out", "ai_size", "depth")}, indent=1))
