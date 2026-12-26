"""Hand-off packages for After Effects (keying / masking) and Nuke (final compositing, shot blending).

Nothing is copied: the scripts point at the EXR and look frames where they are, so a 75 GB shot is not duplicated.
The scripts use only long-standing, documented scripting calls (ExtendScript for After Effects, the Python API for Nuke),
and a manifest records which files, hashes and approvals the package was made from.

NOT TESTED against the real applications (they are not installed where this was written)."""
import glob
import json
import subprocess
import os
import re

import pvcore as C
from pvcore import PVError


def _sources(shot, ver, look_id, exr_dir=None):
    st = C.load_state(shot)
    look = st["looks"].get(look_id) if look_id else None
    if look_id and (not look or look["version"] != ver):
        raise PVError(f"unknown look {look_id} for {ver}")
    s = C.shot_settings(shot)
    exr = exr_dir or os.path.join(C.ver_dir(shot, ver), "exr_preview")
    exrs = sorted(glob.glob(os.path.join(exr, f"{shot}_{ver}_*.exr")))
    if not exrs:
        raise PVError(f"no EXR frames in {exr}; run: pv.py exr {shot} --kind preview")
    first = int(re.search(r"_(\d+)\.exr$", exrs[0]).group(1))
    last = int(re.search(r"_(\d+)\.exr$", exrs[-1]).group(1))
    src = {"exr_pattern": os.path.join(exr, f"{shot}_{ver}_%04d.exr"), "exr_first": first, "exr_last": last, "fps": float(s["fps"])}
    if look:
        ldir = os.path.join(C.ver_dir(shot, ver), "look", look_id, "frames")
        src.update(look_pattern=os.path.join(ldir, "%04d.png"), look_first=1, look_last=look["frames"], look_id=look_id, look_size=look["size"])
    gdir = os.path.join(C.ver_dir(shot, ver), "guides_preview")
    for k, n in (("mask_video", "guide_mask.mp4"), ("depth_video", "guide_depth.mp4")):
        if os.path.exists(os.path.join(gdir, n)):
            src[k] = os.path.join(gdir, n)
    return src, s


def _manifest(shot, ver, kind, src, out):
    g = C.gate_status(shot, ver, full=True)
    m = {"shot": shot, "version": ver, "kind": kind, "created": C.now(), "scene_sha256": g["scene_sha256"], "sources": src,
         "scene_gate": g["scene"].get("state"), "look_gate": g["look"].get("state"), "released_for_final": g["released"],
         "note": "paths are referenced, not copied"}
    json.dump(m, open(out, "w", encoding="utf-8"), indent=1)


_MOVIE = {".mov", ".mp4", ".mxf", ".avi", ".mkv", ".m4v", ".webm"}
_IMG = {".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".dpx", ".tga"}
_NUM = re.compile(r"^(.*?)(\d+)(\.[A-Za-z0-9]+)$")


def resolve_media(path):
    """A movie, a folder of frames, or one frame of a sequence -> {kind, file, pattern, first, last, count}.
    Sequences are found by looking at the real files, so any numbering and padding that exists on disk works."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.exists(path):
        raise PVError(f"not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    if os.path.isfile(path) and ext in _MOVIE:
        return {"kind": "movie", "file": path, "pattern": path, "first": None, "last": None, "count": None}
    folder, only = (path, None) if os.path.isdir(path) else (os.path.dirname(path), path)
    groups = {}
    for n in os.listdir(folder):
        m = _NUM.match(n)
        if m and m.group(3).lower() in _IMG:
            groups.setdefault((m.group(1), len(m.group(2)), m.group(3)), []).append(int(m.group(2)))
    if only:
        m = _NUM.match(os.path.basename(only))
        if m:
            key = (m.group(1), len(m.group(2)), m.group(3))
            groups = {key: groups.get(key, [])}
        elif ext in _IMG:
            return {"kind": "still", "file": only, "pattern": only, "first": 1, "last": 1, "count": 1}
    groups = {k: v for k, v in groups.items() if v}
    if not groups:
        raise PVError(f"no movie or numbered image frames found in {path}")
    (pre, pad, ex), nums = max(groups.items(), key=lambda kv: len(kv[1]))
    nums.sort()
    pat = os.path.join(folder, f"{pre}%0{pad}d{ex}")
    return {"kind": "sequence", "file": pat % nums[0], "pattern": pat, "first": nums[0], "last": nums[-1], "count": len(nums),
            "gaps": nums[-1] - nums[0] + 1 - len(nums)}


def plate_ae(shot, plate, key_effect=None, alpha_hint=None, fps=None):
    """After Effects script for a LIVE-ACTION plate (green / blue screen): imports the plate, applies the keying plugin
    (CorridorKey 2.0 or any other) by effect match name, optionally imports an alpha-hint / roto matte layer, and queues a
    render of the keyed foreground. Nothing here draws a roto matte: that is done in After Effects by the artist."""
    pm = resolve_media(plate)
    am = resolve_media(alpha_hint) if alpha_hint else None
    s = C.shot_settings(shot)
    fps = float(fps or s["fps"])
    app = C.cfg().get("apps", {})
    key_effect = key_effect or app.get("ae_key_effect") or ""
    out = os.path.join(C.shot_dir(shot), "handoff", "plate_ae")
    keyed = os.path.join(C.shot_dir(shot), "plate", "keyed")
    os.makedirs(out, exist_ok=True)
    os.makedirs(keyed, exist_ok=True)
    j = lambda p: json.dumps(p.replace("\\", "/"))
    jsx = f"""// PixelVerse -> After Effects: live-action plate keying.  {shot}
// Run: File > Scripts > Run Script File...
// Result: comp "{shot}_plate_key" with the plate (+ keying effect) and an optional alpha-hint layer, and a render-queue item
// that writes the keyed foreground (RGB + alpha) to {keyed.replace(chr(92), "/")}
(function () {{
  var KEY_EFFECT = {json.dumps(key_effect)};   // effect match name (see tools/ae_print_matchnames.jsx). Empty = none.
  var FPS = {fps};
  app.beginUndoGroup("PixelVerse plate");
  var proj = app.project || app.newProject();
  function imp(first, isSeq) {{
    var io = new ImportOptions(new File(first)); if (isSeq) {{ io.sequence = true; io.forceAlphabetical = false; }}
    return proj.importFile(io);
  }}
  var plate = imp({j(pm["file"])}, {"true" if pm["kind"] == "sequence" else "false"});
  if ({"true" if pm["kind"] != "movie" else "false"}) {{ try {{ plate.mainSource.conformFrameRate = FPS; }} catch (e) {{}} }}
  var comp = proj.items.addComp("{shot}_plate_key", plate.width, plate.height, plate.pixelAspect, plate.duration, plate.frameRate);
  var pl = comp.layers.add(plate); pl.name = "PV_Plate";
  {('var hint = imp(%s, %s); var hl = comp.layers.add(hint); hl.name = "AlphaHint (roto matte)"; hl.moveToEnd();' % (j(am["file"]), "true" if am["kind"] == "sequence" else "false")) if am else "// no alpha-hint layer given"}
  if (KEY_EFFECT) {{
    try {{ pl.property("ADBE Effect Parade").addProperty(KEY_EFFECT); }}
    catch (e) {{ alert("Could not add effect '" + KEY_EFFECT + "'. Check the match name and that the plugin is installed."); }}
  }}
  try {{
    var rq = proj.renderQueue.items.add(comp), om = rq.outputModule(1);
    try {{ om.applyTemplate("Lossless with Alpha"); }} catch (e) {{}}
    om.file = new File({j(os.path.join(keyed, f"{shot}_fg"))});
  }} catch (e) {{ alert("Comp built, but the render queue item could not be created: " + e); }}
  comp.openInViewer();
  app.endUndoGroup();
  alert("Next: choose the AlphaHint layer and output mode (Premultiplied / Straight) in the keying effect, then check the render-queue Output Module is RGB + Alpha (EXR or PNG) before rendering.");
}})();
"""
    jp = os.path.join(out, f"{shot}_plate_ae_build.jsx")
    open(jp, "w", encoding="utf-8").write(jsx)
    _manifest_plain(shot, "after_effects_plate", {"plate": pm, "alpha_hint": am, "key_effect": key_effect, "fps": fps, "keyed_output_dir": keyed},
                    os.path.join(out, "manifest.json"))
    warn = []
    if pm.get("gaps"):
        warn.append(f"the plate sequence has {pm['gaps']} missing frame number(s)")
    return {"script": jp, "dir": out, "run": f'"{app.get("ae_exe") or "AfterFX.exe"}" -r "{jp}"', "keyed_dir": keyed,
            "key_effect": key_effect, "plate": pm, "warnings": warn}


def _manifest_plain(shot, kind, src, out):
    json.dump({"shot": shot, "kind": kind, "created": C.now(), "sources": src, "note": "paths are referenced, not copied"},
              open(out, "w", encoding="utf-8"), indent=1)


# ------------------------------------------------------------------ LTX Alpha Gen (matte from ordinary footage, no green screen)
_AG_MAX_W, _AG_MAX_H, _AG_SEG = 1920, 1088, 121     # limits stated on docs.ltx.io/open-source-model/vfx-post-production/alpha-gen


def _ag_dir(shot, name):
    name = re.sub(r"[^A-Za-z0-9_-]", "_", name or f"{shot}_plate")[:40]
    return name, os.path.join(C.shot_dir(shot), "plate", "alpha_gen", name)


def _in_args(pm, fps):
    if pm["kind"] == "sequence":
        return ["-framerate", str(fps), "-start_number", str(pm["first"]), "-i", pm["pattern"]]
    return ["-i", pm["file"]]


def alpha_gen_prepare(shot, plate, name=None):
    """Cut a plate into the clips LTX Alpha Gen accepts: at most 1920x1088, sides divisible by 32 (padded, not stretched), at most 121
    frames per clip with a frame count of the form 8n+1. Writes in/seg_NNN.mp4 and a manifest. This app does not run the model
    (it needs a very large GPU, or a hosted service: see docs). Put each result back into out/ named seg_NNN.<ext>, then run join."""
    pm = resolve_media(plate)
    if pm["kind"] == "still":
        raise PVError("Alpha Gen needs a movie or an image sequence")
    s = C.shot_settings(shot)
    fps = float(s["fps"])
    if pm["kind"] == "movie":
        info = C.probe_movie(pm["file"])
        W, H, N = info["size"][0], info["size"][1], info["frames"]
    else:
        r = subprocess.run([C.ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", pm["file"]],
                           capture_output=True, text=True)
        if r.returncode:
            raise PVError("ffprobe failed on the first frame: " + r.stderr[:200])
        st = json.loads(r.stdout)["streams"][0]
        W, H, N = int(st["width"]), int(st["height"]), pm["count"]
    f = min(_AG_MAX_W / W, _AG_MAX_H / H, 1.0)
    sw, sh = max(2, int(W * f) // 2 * 2), max(2, int(H * f) // 2 * 2)
    pw, ph = -(-sw // 32) * 32, -(-sh // 32) * 32
    name, root = _ag_dir(shot, name)
    for d in ("in", "out", "matte"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    first = pm["first"] if pm["kind"] == "sequence" else 1
    segs, start = [], 0
    while start < N:
        used = min(_AG_SEG, N - start)
        fin = 1 if used == 1 else -(-(used - 1) // 8) * 8 + 1          # next 8n+1
        sid = len(segs) + 1
        fn = f"seg_{sid:03d}.mp4"
        vf = (f"trim=start_frame={start}:end_frame={start + used},setpts=N/FRAME_RATE/TB,scale={sw}:{sh}:flags=lanczos,"
              f"pad={pw}:{ph}:0:0:black" + (f",tpad=stop_mode=clone:stop={fin - used}" if fin > used else "") + ",format=yuv420p")
        cmd = [C.ffmpeg(), "-y", "-v", "error"] + _in_args(pm, fps) + ["-vf", vf, "-r", str(fps), "-c:v", "libx264", "-crf", "10",
                                                                         "-movflags", "+faststart", os.path.join(root, "in", fn)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise PVError("ffmpeg failed: " + r.stderr[-300:])
        segs.append({"id": sid, "file": fn, "start": start, "used": used, "frames_in_clip": fin})
        start += used
    man = {"shot": shot, "name": name, "plate": pm, "plate_size": [W, H], "scaled_size": [sw, sh], "padded_size": [pw, ph], "fps": fps,
           "first_frame_number": first, "frames": N, "segments": segs, "created": C.now()}
    json.dump(man, open(os.path.join(root, "manifest.json"), "w"), indent=1)
    open(os.path.join(root, "README.txt"), "w", encoding="utf-8").write(
        "LTX Alpha Gen (beta). Settings from docs.ltx.io, not verified by running the model here:\n"
        "- adapter ltx-2.5-22b-ic-lora-alpha-gen-0.9.safetensors at strength 1.0, EMPTY prompt, distilled LTX-2.5 22B base\n"
        "- ComfyUI: the LTX-2.5 single-stage video-to-video IC-LoRA workflow with the Alpha Gen adapter selected\n"
        "- every clip in in/ already meets the size and frame-count rules (8n+1, <=121 frames, sides divisible by 32)\n"
        "- the model picks the main subject by itself: you cannot choose which element is matted\n"
        "- save each result as out/seg_001.mp4, out/seg_002.mp4 ... (any video extension), then press Join in PixelVerse Studio\n"
        "- check hair, translucent edges, motion blur and the joins between clips before using the matte\n")
    warn = []
    if len(segs) > 1:
        warn.append(f"{len(segs)} clips: the matte can jump at clip joins (frames {', '.join(str(sg['start'] + first) for sg in segs[1:])}); check those frames")
    if f < 1:
        warn.append(f"the plate was scaled down from {W}x{H} to {sw}x{sh} (model limit); the matte is scaled back up on join, so fine edges are softer")
    if fin_pad := [sg for sg in segs if sg["frames_in_clip"] > sg["used"]]:
        warn.append(f"the last clip was padded with {fin_pad[-1]['frames_in_clip'] - fin_pad[-1]['used']} repeated frame(s) to reach 8n+1; they are discarded on join")
    return {"dir": root, "in_dir": os.path.join(root, "in"), "out_dir": os.path.join(root, "out"), "segments": segs, "padded_size": [pw, ph],
            "warnings": warn, "name": name}


def alpha_gen_join(shot, name=None):
    """Turn the model's matte clips back into a grey PNG sequence at the plate's own size and frame numbers: matte/matte.NNNN.png."""
    name, root = _ag_dir(shot, name)
    mp = os.path.join(root, "manifest.json")
    if not os.path.exists(mp):
        raise PVError("nothing prepared under that name: run Prepare first")
    m = json.load(open(mp, encoding="utf-8"))
    W, H = m["plate_size"]
    sw, sh = m["scaled_size"]
    pw, ph = m["padded_size"]
    outd = os.path.join(root, "out")
    miss = []
    for sg in m["segments"]:
        cand = [n for n in sorted(os.listdir(outd)) if n.startswith(f"seg_{sg['id']:03d}") and os.path.splitext(n)[1].lower() in _MOVIE]
        if not cand:
            miss.append(f"seg_{sg['id']:03d}")
            continue
        src = os.path.join(outd, cand[0])
        n = C.probe_movie(src)["frames"]
        if n < sg["used"]:
            raise PVError(f"{cand[0]} has {n} frames but {sg['used']} are needed")
        vf = (f"scale={pw}:{ph}:flags=bicubic:out_range=full,crop={sw}:{sh}:0:0,scale={W}:{H}:flags=lanczos,format=gray")
        r = subprocess.run([C.ffmpeg(), "-y", "-v", "error", "-i", src, "-vf", vf, "-frames:v", str(sg["used"]), "-start_number",
                            str(m["first_frame_number"] + sg["start"]), os.path.join(root, "matte", "matte.%04d.png")],
                           capture_output=True, text=True)
        if r.returncode:
            raise PVError("ffmpeg failed: " + r.stderr[-300:])
    if miss:
        raise PVError("missing results for " + ", ".join(miss) + f" in {outd} (name them seg_001.mp4 ...)")
    mm = resolve_media(os.path.join(root, "matte"))
    return {"matte_dir": os.path.join(root, "matte"), "matte": mm, "frames": mm["count"], "size": [W, H], "name": name,
            "next": "use this folder as the alpha hint for CorridorKey, or as the matte in the Nuke hand-off"}


def corridorkey_prepare(shot, plate, alpha_hint, name=None):
    """Lay out one clip the way the free CorridorKey CLI expects (Input/ and AlphaHint/ inside a clip folder) and write a .bat with the
    commands its README documents. The command-line arguments below come from the README, not from a run: no CorridorKey was available
    here. Outputs (Matte/, FG/, Processed/, Comp/) are read back by the Nuke hand-off: point its keyed-foreground field at Processed/."""
    pm = resolve_media(plate)
    am = resolve_media(alpha_hint) if alpha_hint else None
    if not am:
        raise PVError("CorridorKey needs a rough alpha hint (black and white, it does not have to be precise): a rough chroma key or an After Effects Roto Brush matte")
    name = re.sub(r"[^A-Za-z0-9_-]", "_", name or f"{shot}_plate")[:40]
    root = os.path.join(C.shot_dir(shot), "plate", "corridorkey")
    clip = os.path.join(root, name)
    os.makedirs(os.path.join(clip, "Input"), exist_ok=True)
    os.makedirs(os.path.join(clip, "AlphaHint"), exist_ok=True)

    def put(m, dest):
        import shutil
        files = [m["file"]] if m["kind"] != "sequence" else [m["pattern"] % i for i in range(m["first"], m["last"] + 1) if os.path.exists(m["pattern"] % i)]
        for f in files:
            t = os.path.join(dest, os.path.basename(f))
            if os.path.exists(t):
                continue
            try:
                os.link(f, t)          # no extra disk use when on the same drive
            except OSError:
                shutil.copy2(f, t)
        return len(files)
    n1, n2 = put(pm, os.path.join(clip, "Input")), put(am, os.path.join(clip, "AlphaHint"))
    cfgd = C.cfg().get("apps", {}).get("corridorkey_dir", "<folder where CorridorKey is installed>")
    bat = os.path.join(root, f"run_corridorkey_{name}.bat")
    open(bat, "w", encoding="utf-8").write(
        "@echo off\r\nrem Commands as documented in the CorridorKey README (not run by the author of this script).\r\n"
        f'cd /d "{cfgd}"\r\nrem 1) lets CorridorKey register the clip folder (it asks a few questions: gamma, despill, despeckle, refiner)\r\n'
        f'uv run python corridorkey_cli.py wizard --win_path "{root}"\r\nrem 2) process every clip that has Input + AlphaHint\r\n'
        "uv run python corridorkey_cli.py run_inference --backend torch\r\npause\r\n")
    json.dump({"clip": clip, "input_files": n1, "alpha_hint_files": n2, "plate": pm, "alpha_hint": am,
               "outputs_expected": ["Matte/ (linear alpha EXR)", "FG/ (straight colour, sRGB primaries: convert to linear)", "Processed/ (premultiplied linear RGBA EXR)", "Comp/ (preview PNG)"]},
              open(os.path.join(clip, "manifest.json"), "w"), indent=1)
    warn = []
    if n1 != n2 and pm["kind"] == "sequence" and am["kind"] == "sequence":
        warn.append(f"the plate has {n1} frames but the alpha hint has {n2}: they must pair frame by frame")
    return {"script": bat, "dir": clip, "ck_run": f'"{bat}"', "warnings": warn, "outputs_dir": os.path.join(clip, "Processed")}


def after_effects(shot, ver, look_id, size=None, exr_dir=None, key_effect=None):
    src, s = _sources(shot, ver, look_id, exr_dir)
    W, H = size or (s["final_w"], s["final_h"])
    app = C.cfg().get("apps", {})
    key_effect = key_effect or app.get("ae_key_effect") or ""
    out = os.path.join(C.shot_dir(shot), "handoff", f"{ver}_ae")
    os.makedirs(out, exist_ok=True)
    n = src["exr_last"] - src["exr_first"] + 1
    q = lambda p: json.dumps(p.replace("\\", "/"))
    jsx = f"""// PixelVerse -> After Effects.  {shot} {ver}  look: {look_id or "none"}
// Run: File > Scripts > Run Script File...   or:   AfterFX.exe -r "<this file>"
// Layers, top to bottom: PV_Key (look, with the keying effect if configured), PV_Mask (guide mask, used as a luma matte), CG Combined (reference).
(function () {{
  var KEY_EFFECT = {json.dumps(key_effect)};   // match name of the keying/masking plugin to apply, e.g. from Effect > your plugin. Empty = none.
  app.beginUndoGroup("PixelVerse hand-off");
  var proj = app.project || app.newProject();
  try {{ proj.bitsPerChannel = 32; proj.linearBlending = true; }} catch (e) {{}}
  var comp = proj.items.addComp("{shot}_{ver}", {W}, {H}, 1.0, {n} / {src['fps']}, {src['fps']});
  function seq(first, name) {{
    var io = new ImportOptions(new File(first)); io.sequence = true; io.forceAlphabetical = false;
    var it = proj.importFile(io); it.name = name; return it;
  }}
  var layers = [];
  var cg = seq({q(src['exr_pattern'] % src['exr_first'])}, "CG Combined EXR");
  var cgl = comp.layers.add(cg); cgl.name = "CG Combined (reference)";
  cgl.property("Transform").property("Scale").setValue([100 * {W} / cg.width, 100 * {H} / cg.height]);
  {"" if "mask_video" in src else "// no mask guide found"}
  {('var mk = proj.importFile(new ImportOptions(new File(%s))); var mkl = comp.layers.add(mk); mkl.name = "PV_Mask"; mkl.property("Transform").property("Scale").setValue([100 * %d / mk.width, 100 * %d / mk.height]);' % (q(src['mask_video']), W, H)) if "mask_video" in src else "var mkl = null;"}
  {('var lk = seq(%s, "AI look"); var lkl = comp.layers.add(lk); lkl.name = "PV_Key"; lkl.property("Transform").property("Scale").setValue([100 * %d / lk.width, 100 * %d / lk.height]); lkl.moveToBeginning();' % (q(src['look_pattern'] % src['look_first']), W, H)) if "look_pattern" in src else "var lkl = null; // no look selected: pass --look to include the AI look"}
  if (lkl && mkl) {{
    mkl.moveAfter(lkl);
    try {{ lkl.setTrackMatte(mkl, TrackMatteType.LUMA); }} catch (e) {{ try {{ lkl.trackMatteType = TrackMatteType.LUMA; }} catch (e2) {{}} }}
  }}
  if (lkl && KEY_EFFECT) {{
    try {{ lkl.property("ADBE Effect Parade").addProperty(KEY_EFFECT); }}
    catch (e) {{ alert("Could not add effect '" + KEY_EFFECT + "'. Check the match name and that the plugin is installed."); }}
  }}
  comp.openInViewer();
  app.endUndoGroup();
}})();
"""
    jp = os.path.join(out, f"{shot}_{ver}_ae_build.jsx")
    open(jp, "w", encoding="utf-8").write(jsx)
    _manifest(shot, ver, "after_effects", src, os.path.join(out, "manifest.json"))
    exe = app.get("ae_exe")
    return {"script": jp, "dir": out, "run": f'"{exe or "AfterFX.exe"}" -r "{jp}"', "key_effect": key_effect}


def nuke(shot, ver, look_id, size=None, exr_dir=None, blend_with=None, overlap=8, fg=None, roto=None):
    """Nuke Python script that builds the comp (run with: Nuke -t build.py, or File > Script Editor).
    Graph: CG Combined (B) <- AI look reformatted to full size, mask copied into its alpha (A) -> Merge over -> Write EXR.
    blend_with: [(shot, ver, look_id), ...] appended after this shot with an `overlap`-frame cross dissolve.
    fg: {"path": keyed foreground frames (folder / one frame / movie), "premultiplied": bool, "colorspace": str}. The keyed live-action
    foreground is merged OVER the Blender render (the replacement background), for the first shot only.
    roto: {"plate", "matte", "colorspace", "erode", "blur"} for footage WITHOUT a green screen: the plate stays the background, the
    Blender render (the 3D elements, which needs a transparent film) is merged over it as the mid-ground, and the part of the plate selected
    by the matte (e.g. from LTX Alpha Gen) goes on top: plate < 3D mid-ground < rotoed element. First shot only."""
    src, s = _sources(shot, ver, look_id, exr_dir)
    W, H = size or (s["final_w"], s["final_h"])
    out = os.path.join(C.shot_dir(shot), "handoff", f"{ver}_nuke")
    os.makedirs(out, exist_ok=True)
    shots = [(shot, ver, look_id, src)]
    fgd, warnings = None, []
    if fg and fg.get("path"):
        fm = resolve_media(fg["path"])
        n_cg = src["exr_last"] - src["exr_first"] + 1
        if fm["count"] and fm["count"] != n_cg:
            warnings.append(f"keyed foreground has {fm['count']} frames but the CG has {n_cg}: check the frame ranges and offsets")
        if fm.get("gaps"):
            warnings.append(f"the keyed foreground has {fm['gaps']} missing frame number(s)")
        fgd = {"file": fm["pattern"].replace("\\", "/"), "first": fm["first"] if fm["first"] is not None else 1,
               "last": fm["last"] if fm["last"] is not None else n_cg, "premult": bool(fg.get("premultiplied", True)),
               "colorspace": fg.get("colorspace") or ""}
    rod = None
    if roto and roto.get("plate") and roto.get("matte"):
        pm_, mm_ = resolve_media(roto["plate"]), resolve_media(roto["matte"])
        n_cg = src["exr_last"] - src["exr_first"] + 1
        if not C.shot_settings(shot).get("film_transparent"):
            warnings.append("the CG is rendered with an opaque background, so it will cover the whole plate: enable 'transparent film' for 3D mid-ground elements and re-render the EXRs")
        if pm_["count"] and mm_["count"] and pm_["count"] != mm_["count"]:
            warnings.append(f"the plate has {pm_['count']} frames but the matte has {mm_['count']}")
        if pm_["count"] and pm_["count"] != n_cg:
            warnings.append(f"the plate has {pm_['count']} frames but the CG has {n_cg}: check the frame ranges and offsets")
        rod = {"plate": pm_["pattern"].replace("\\", "/"), "pfirst": pm_["first"] if pm_["first"] is not None else 1,
               "plast": pm_["last"] if pm_["last"] is not None else n_cg, "matte": mm_["pattern"].replace("\\", "/"),
               "mfirst": mm_["first"] if mm_["first"] is not None else 1, "mlast": mm_["last"] if mm_["last"] is not None else n_cg,
               "colorspace": roto.get("colorspace") or "", "erode": float(roto.get("erode") or 0), "blur": float(roto.get("blur") or 0)}
    for sh, v, lk in (blend_with or []):
        shots.append((sh, v, lk, _sources(sh, v, lk)[0]))
    wr = os.path.join(out, "comp", f"{shot}_{ver}_comp.%04d.exr")
    os.makedirs(os.path.dirname(wr), exist_ok=True)
    body = ["import nuke", f"W, H, OVERLAP = {W}, {H}, {int(overlap)}", "nuke.addFormat('%d %d 1.0 PixelVerse_final' % (W, H))",
            "nuke.root()['format'].setValue('PixelVerse_final')", f"nuke.root()['fps'].setValue({src['fps']})", "",
            "def build_shot(d):", "    cg = nuke.nodes.Read(file=d['exr'], first=d['first'], last=d['last'], origfirst=d['first'], origlast=d['last'], name='Read_CG')",
            "    cg_rf = nuke.nodes.Reformat(inputs=[cg], type='to format', format='PixelVerse_final', resize='fit')", "    node = cg_rf",
            "    if d.get('look'):",
            "        lk = nuke.nodes.Read(file=d['look'], first=1, last=d['look_last'], origfirst=1, origlast=d['look_last'], name='Read_AI_look')",
            "        lk = nuke.nodes.Reformat(inputs=[lk], type='to format', format='PixelVerse_final', resize='fill', filter='Lanczos6')",
            "        if d.get('mask'):",
            "            mk = nuke.nodes.Read(file=d['mask'], name='Read_mask')",
            "            mk = nuke.nodes.Reformat(inputs=[mk], type='to format', format='PixelVerse_final', resize='fill')",
            "            lk = nuke.nodes.Copy(inputs=[lk, mk], from0='rgba.red', to0='rgba.alpha', name='Mask_to_alpha')   # B=look, A=mask",
            "        node = nuke.nodes.Merge2(inputs=[cg_rf, lk], operation='over', name='Look_over_CG')                 # B=CG, A=look",
            "    fg = d.get('fg')",
            "    if fg:   # keyed live-action foreground over the Blender render (the replacement background)",
            "        f = nuke.nodes.Read(file=fg['file'], first=fg['first'], last=fg['last'], origfirst=fg['first'], origlast=fg['last'], name='Read_keyed_FG')",
            "        if fg['colorspace']:",
            "            try: f['colorspace'].setValue(fg['colorspace'])",
            "            except Exception: print('colorspace %r not found: set it on Read_keyed_FG by hand' % fg['colorspace'])",
            "        f = nuke.nodes.Reformat(inputs=[f], type='to format', format='PixelVerse_final', resize='fit', filter='Lanczos6')",
            "        f = nuke.nodes.TimeOffset(inputs=[f], time_offset=d['first'] - fg['first'], name='FG_align_to_CG')",
            "        if not fg['premult']: f = nuke.nodes.Premult(inputs=[f], name='Premult_FG')   # keyer output was Straight",
            "        node = nuke.nodes.Merge2(inputs=[node, f], operation='over', name='FG_over_BG')                       # B=render, A=keyed FG",
            "    ro = d.get('roto')",
            "    if ro:   # no green screen: plate (background) < 3D mid-ground < the part of the plate selected by the matte",
            "        pl = nuke.nodes.Read(file=ro['plate'], first=ro['pfirst'], last=ro['plast'], origfirst=ro['pfirst'], origlast=ro['plast'], name='Read_plate')",
            "        if ro['colorspace']:",
            "            try: pl['colorspace'].setValue(ro['colorspace'])",
            "            except Exception: print('colorspace %r not found: set it on Read_plate by hand' % ro['colorspace'])",
            "        pl = nuke.nodes.Reformat(inputs=[pl], type='to format', format='PixelVerse_final', resize='fit', filter='Lanczos6')",
            "        pl = nuke.nodes.TimeOffset(inputs=[pl], time_offset=d['first'] - ro['pfirst'], name='Plate_align_to_CG')",
            "        mt = nuke.nodes.Read(file=ro['matte'], first=ro['mfirst'], last=ro['mlast'], origfirst=ro['mfirst'], origlast=ro['mlast'], name='Read_matte')",
            "        try: mt['raw'].setValue(True)   # a matte is data: no colour transform",
            "        except Exception: pass",
            "        mt = nuke.nodes.Reformat(inputs=[mt], type='to format', format='PixelVerse_final', resize='fit')",
            "        mt = nuke.nodes.TimeOffset(inputs=[mt], time_offset=d['first'] - ro['mfirst'], name='Matte_align_to_CG')",
            "        if ro['erode']: mt = nuke.nodes.FilterErode(inputs=[mt], size=ro['erode'], name='Matte_erode')",
            "        if ro['blur']: mt = nuke.nodes.Blur(inputs=[mt], size=ro['blur'], name='Matte_soften')",
            "        el = nuke.nodes.Copy(inputs=[pl, mt], from0='rgba.red', to0='rgba.alpha', name='Matte_to_alpha')   # B=plate, A=matte",
            "        el = nuke.nodes.Premult(inputs=[el], name='Premult_element')",
            "        mid = nuke.nodes.Merge2(inputs=[pl, node], operation='over', name='CG_over_plate')                   # B=plate, A=3D mid-ground",
            "        node = nuke.nodes.Merge2(inputs=[mid, el], operation='over', name='Element_over_CG')                  # B=plate+3D, A=rotoed element",
            "    return node", ""]
    items = []
    for i, (sh, v, lk, sr) in enumerate(shots):
        items.append({"exr": sr["exr_pattern"].replace("\\", "/"), "first": sr["exr_first"], "last": sr["exr_last"],
                      "look": sr.get("look_pattern", "").replace("\\", "/") or None, "look_last": sr.get("look_last"),
                      "mask": (sr.get("mask_video") or "").replace("\\", "/") or None, "name": f"{sh}_{v}",
                      "fg": fgd if i == 0 else None, "roto": rod if i == 0 else None})
    body += [f"SHOTS = {json.dumps(items, indent=1)}", "nodes = [build_shot(d) for d in SHOTS]", "out = nodes[0]", "start = SHOTS[0]['first']",
             "end = SHOTS[0]['last']", "for d, n in zip(SHOTS[1:], nodes[1:]):",
             "    # place the next shot so its first frame starts OVERLAP frames before the previous one ends, then dissolve across the overlap",
             "    shift = (end - OVERLAP + 1) - d['first']", "    t = nuke.nodes.TimeOffset(inputs=[n], time_offset=shift)",
             "    dis = nuke.nodes.Dissolve(inputs=[out, t])", "    dis['which'].setAnimated()",
             "    dis['which'].setValueAt(0, end - OVERLAP + 1)", "    dis['which'].setValueAt(1, end)", "    out = dis", "    end = d['last'] + shift",
             "nuke.root()['first_frame'].setValue(start)", "nuke.root()['last_frame'].setValue(end)",
             f"w = nuke.nodes.Write(inputs=[out], file={json.dumps(wr.replace(chr(92), '/'))}, file_type='exr', channels='rgba', datatype='16 bit half', name='Write_comp')",
             f"nuke.scriptSaveAs({json.dumps(os.path.join(out, f'{shot}_{ver}_comp.nk').replace(chr(92), '/'))}, overwrite=1)",
             "print('saved; render with: Nuke -x script.nk %d,%d' % (start, end))"]
    sp = os.path.join(out, f"{shot}_{ver}_nuke_build.py")
    open(sp, "w", encoding="utf-8").write("\n".join(body) + "\n")
    _manifest(shot, ver, "nuke", {"shots": items, "overlap": overlap}, os.path.join(out, "manifest.json"))
    exe = C.cfg().get("apps", {}).get("nuke_exe", "Nuke")
    return {"script": sp, "dir": out, "warnings": warnings, "build": f'"{exe}" -t "{sp}"', "render": f'"{exe}" -x "{os.path.join(out, f"{shot}_{ver}_comp.nk")}"'}
