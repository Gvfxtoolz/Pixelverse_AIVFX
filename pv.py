#!/usr/bin/env python3
"""PixelVerse Studio - command line.  python pv.py --help

Typical order for one shot (SH010):
  init       python pv.py init SH010                      Route B: build the scene from the plan / brief
             python pv.py init SH010 --blend my.blend     Route A: register an existing .blend
  inspect    python pv.py inspect SH010                   what is in the scene, fingerprints, missing files
  blockout   python pv.py blockout SH010                  numbered preview movie  -> FIRST APPROVAL GATE
  exr-test   python pv.py exr SH010 --kind sample         small EXR test, then:  python pv.py verify SH010
  review     python pv.py review SH010                    local review page: notes, side-by-side, approve
  exr        python pv.py exr SH010 --kind preview        (needs scene approval) EXRs that feed the AI
  guides     python pv.py guides SH010
  look       python pv.py look SH010                      moving AI look preview -> SECOND APPROVAL GATE
  final      python pv.py final SH010                     refuses unless BOTH approvals match the files on disk
"""
import argparse
import subprocess
import glob
import json
import os
import shutil
import sys

import pvcore as C
from pvcore import PVError

DEFAULT_PLAN = {"layout": {"pillar": {"pos": [-0.8, 0.0, 0.0], "r": 0.45}}}


def pick(a):
    return a.version or C.latest(a.shot)


# ------------------------------------------------------------------ init / revise
def cmd_init(a):
    shot = a.shot
    if C.versions(shot):
        raise PVError(f"{shot} already has versions {C.versions(shot)}; use 'revise' to start a new one")
    ver = "v001"
    os.makedirs(os.path.dirname(C.blend_path(shot, ver)), exist_ok=True)
    os.makedirs(C.ver_dir(shot, ver), exist_ok=True)
    dst = C.blend_path(shot, ver)
    cfgp = C.write_shot_cfg(shot, ver)
    if a.blend:
        if not os.path.exists(a.blend):
            raise PVError(f"{a.blend} not found")
        shutil.copy2(a.blend, dst)          # the original file is never touched
        route = "A (existing .blend)"
    else:
        plan = DEFAULT_PLAN
        if a.plan:
            plan = json.load(open(a.plan, encoding="utf-8"))
        pp = os.path.join(C.ver_dir(shot, ver), "plan.json")
        json.dump(plan, open(pp, "w", encoding="utf-8"), indent=1)
        C.blender("build_test_scene.py", ["--cfg", cfgp, "--plan", pp, "--out", dst])
        route = "B (built from plan)"
    with C.Tx(shot) as st:
        st["versions"][ver] = {"route": route, "parent": None, "created": C.now(), "sha256_at_registration": C.sha256_file(dst)}
        C.event(st, f"{shot} {ver} registered via route {route}")
    print(f"[pv] {shot} {ver} ready: {dst}")
    cmd_inspect(argparse.Namespace(shot=shot, version=ver))


def cmd_import(a):
    """Route A from a DCC export: Maya / Houdini / Unreal -> FBX, Alembic or USD -> .blend -> normal pipeline."""
    shot = a.shot
    if C.versions(shot):
        raise PVError(f"{shot} already has versions; import creates v001 only. Use 'revise' for changes.")
    ver = "v001"
    os.makedirs(os.path.dirname(C.blend_path(shot, ver)), exist_ok=True)
    os.makedirs(C.ver_dir(shot, ver), exist_ok=True)
    cfgp = C.write_shot_cfg(shot, ver)
    args = ["--cfg", cfgp, "--src", os.path.abspath(a.src), "--out", C.blend_path(shot, ver)]
    if a.meters_per_unit:
        args += ["--meters-per-unit", a.meters_per_unit]
    if getattr(a, "plate_size", None):
        args += ["--plate-size", a.plate_size]
    C.blender("import_dcc.py", args)
    rep = json.load(open(C.blend_path(shot, ver) + ".import_report.json", encoding="utf-8"))
    with C.Tx(shot) as st:
        st["versions"][ver] = {"route": f"A (imported {rep['format']})", "parent": None, "created": C.now(),
                               "sha256_at_registration": C.sha256_file(C.blend_path(shot, ver)), "import_warnings": rep["warnings"]}
        C.event(st, f"{shot} {ver} imported from {os.path.basename(a.src)}; warnings: {len(rep['warnings'])}")
    for w in rep["warnings"]:
        print("[pv] WARNING:", w)
    cmd_inspect(argparse.Namespace(shot=shot, version=ver))


def cmd_inspect(a):
    ver = pick(a)
    cfgp = C.write_shot_cfg(a.shot, ver)
    out = os.path.join(C.ver_dir(a.shot, ver), "inspect.json")
    C.blender("inspect_scene.py", ["--cfg", cfgp, "--blend", C.blend_path(a.shot, ver), "--out", out])
    rep = json.load(open(out, encoding="utf-8"))
    with C.Tx(a.shot) as st:
        st["versions"].setdefault(ver, {})["fingerprints"] = rep["fingerprints"]
    print("[pv] problems:", rep.get("problems") or "none", "| missing dependencies:", rep.get("missing_dependencies") or "none")
    print("[pv] fingerprints:", json.dumps(rep["fingerprints"]))


def cmd_revise(a):
    src = a.src or C.latest(a.shot)
    new = C.next_version(a.shot)
    shutil.copy2(C.blend_path(a.shot, src), C.blend_path(a.shot, new))
    os.makedirs(C.ver_dir(a.shot, new), exist_ok=True)
    st0 = C.load_state(a.shot)
    open_ids = [n["id"] for n in st0["notes"] if n["version"] == src and n["status"] == "open"]
    with C.Tx(a.shot) as st:
        st["versions"][new] = {"route": st["versions"].get(src, {}).get("route", "?"), "parent": src, "created": C.now(),
                               "addresses": open_ids, "sha256_at_registration": C.sha256_file(C.blend_path(a.shot, new))}
        C.event(st, f"{new} created from {src}; addresses {open_ids or 'no notes'}")
    print(f"[pv] {new} is a copy of {src}. Edit {C.blend_path(a.shot, new)} (Blender), then:\n"
          f"     python pv.py inspect {a.shot} {new}\n     python pv.py compare {a.shot} {src} {new}\n     python pv.py blockout {a.shot} {new}")
    if open_ids:
        print("[pv] open notes this revision should address:", ", ".join(open_ids))


def cmd_compare(a):
    """Which element groups changed between two versions, checked against what the notes asked to change."""
    out = {}
    for v in (a.old, a.new):
        p = os.path.join(C.ver_dir(a.shot, v), "inspect.json")
        if not os.path.exists(p) or C.sha256_file(C.blend_path(a.shot, v)) != C.load_state(a.shot)["versions"].get(v, {}).get("inspected_sha"):
            cmd_inspect(argparse.Namespace(shot=a.shot, version=v))
            with C.Tx(a.shot) as st:
                st["versions"][v]["inspected_sha"] = C.sha256_file(C.blend_path(a.shot, v))
        out[v] = json.load(open(p, encoding="utf-8"))["fingerprints"]
    st = C.load_state(a.shot)
    addressed = [n for n in st["notes"] if n["id"] in st["versions"].get(a.new, {}).get("addresses", [])]
    allowed = {g for n in addressed for g in n["change"]}
    changed = [g for g in C.CHANGE_GROUPS if out[a.old].get(g) != out[a.new].get(g)]
    unrequested = [g for g in changed if g not in allowed]
    print(f"[pv] {a.old} -> {a.new}")
    for g in C.CHANGE_GROUPS:
        tag = "unchanged" if g not in changed else ("changed (requested by a note)" if g in allowed else "CHANGED - NOT REQUESTED")
        print(f"     {g:10s} {tag}")
    report = {"old": a.old, "new": a.new, "changed": changed, "requested": sorted(allowed), "unrequested": unrequested}
    json.dump(report, open(os.path.join(C.shot_dir(a.shot), "review", f"compare_{a.old}_{a.new}.json"), "w"), indent=1)
    if unrequested:
        print(f"[pv] WARNING: {unrequested} changed but no note asked for it. Approved elements must be preserved: revert them or add a note with --change.")
    side_by_side(a.shot, a.old, a.new)


def side_by_side(shot, old, new):
    st = C.load_state(shot)
    mv = [st["blockouts"].get(v) for v in (old, new)]
    if not all(mv):
        print("[pv] side-by-side movie skipped: both versions need a blockout (python pv.py blockout ...)")
        return
    out = os.path.join(C.shot_dir(shot), "review", f"compare_{old}_{new}.mp4")
    f = C.font_arg()
    fc = (f"[0:v]scale=-2:ih,drawtext={f}text='PREVIOUS {old}':x=w-tw-12:y=h-th-12:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6[a];"
          f"[1:v]scale=-2:ih,drawtext={f}text='REVISED {new}':x=w-tw-12:y=h-th-12:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6[b];"
          f"[a][b]hstack=inputs=2,format=yuv420p")
    C.run([C.ffmpeg(), "-y", "-loglevel", "error", "-i", os.path.join(C.shot_dir(shot), mv[0]["movie"]),
           "-i", os.path.join(C.shot_dir(shot), mv[1]["movie"]), "-filter_complex", fc, "-c:v", "libx264", "-crf", "16",
           "-movflags", "+faststart", out])
    print("[pv] side-by-side:", out, "(each half carries its own burned-in version and frame number)")


# ------------------------------------------------------------------ blockout
def cmd_blockout(a):
    ver = pick(a)
    s = C.shot_settings(a.shot)
    cfgp = C.write_shot_cfg(a.shot, ver)
    sha = C.live_sha(a.shot, ver)
    d = os.path.join(C.ver_dir(a.shot, ver), "blockout")
    key = json.dumps({"sha": sha, "w": s["preview_w"], "h": s["preview_h"], "n": [s["frame_start"], s["frame_end"]]})
    C.prepare_dir(os.path.join(d, "frames"), key)
    C.blender("render_passes.py", ["--cfg", cfgp, "--blend", C.blend_path(a.shot, ver), "--mode", "blockout",
                                   "--out", os.path.join(d, "frames"), "--size", f"{s['preview_w']}x{s['preview_h']}"])
    tag = f"{a.shot}_{ver}"
    movie = os.path.join(d, f"{tag}_blockout.mp4")
    C.run([C.ffmpeg(), "-y", "-loglevel", "error", "-framerate", s["fps"], "-start_number", s["frame_start"],
           "-i", os.path.join(d, "frames", f"{tag}_blockout_%04d.png"), "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p",
           "-c:v", "libx264", "-crf", "14", "-movflags", "+faststart", movie])
    info = C.probe_movie(movie)
    want = s["frame_end"] - s["frame_start"] + 1
    if info["frames"] != want:
        raise PVError(f"blockout has {info['frames']} frames, expected {want}")
    with C.Tx(a.shot) as st:
        st["blockouts"][ver] = {"scene_sha256": sha, "movie": os.path.relpath(movie, C.shot_dir(a.shot)).replace("\\", "/"),
                                "movie_sha256": C.sha256_file(movie), "frames": info["frames"], "size": info["size"],
                                "fps": s["fps"], "time": C.now()}
        C.event(st, f"blockout rendered for {ver}: {info['frames']} frames {info['size'][0]}x{info['size'][1]}")
    gate_banner(a.shot, ver)


def gate_banner(shot, ver):
    g = C.gate_status(shot, ver)
    print("\n" + "=" * 70)
    print(f" APPROVAL GATE 1 (scene)  {shot} {ver}   state: {g['scene'].get('state')}")
    if g["scene"].get("preview"):
        p = g["scene"]["preview"]
        print(f" preview : {os.path.join(C.shot_dir(shot), p['movie'])}  ({p['frames']} frames, {p['size'][0]}x{p['size'][1]})")
        print(f" scene   : sha256 {g['scene_sha256'][:16]}...   preview sha256 {p['sha256'][:16]}...")
    print(f" review  : python pv.py review {shot}        (browser page: play, add notes, approve)")
    print(f" note    : python pv.py note {shot} {ver} --frames 24-48 --text \"keep camera and timing, reduce the fog\"")
    print(f" approve : python pv.py approve {shot} {ver} --gate scene --by \"<director>\"")
    print(" Nothing after this gate runs until it is approved.")
    print("=" * 70)


# ------------------------------------------------------------------ exr
def exr_dir(shot, ver, kind):
    if kind == "final":
        return os.path.join(C.final_dir(shot, ver), "exr")
    return os.path.join(C.ver_dir(shot, ver), "exr_" + kind)


def cmd_exr(a):
    if a.kind != "final":
        return _exr(a)
    from studio import attempts
    C.require_released(a.shot, pick(a))
    with attempts.running(a.shot, None, kind="final", version=pick(a), place="render", reason=getattr(a, "reason", None), why=getattr(a, "why", None),
                          by=getattr(a, "by", None)) as rec:
        attempts.begun(rec)
        _exr(a)


def _exr(a):
    ver = pick(a)
    s = C.shot_settings(a.shot)
    if a.kind == "preview":
        C.require_scene_approved(a.shot, ver)
    elif a.kind == "final":
        C.require_released(a.shot, ver)
    if a.kind == "sample":
        w, h, spp, frames, dn = s["sample_w"], s["sample_h"], s["sample_samples"], s["sample_frames"], "false"
    elif a.kind == "preview":
        w, h, spp, frames, dn = s["preview_w"], s["preview_h"], s["preview_exr_samples"], "", "false"
    else:
        w, h, spp, frames, dn = s["final_w"], s["final_h"], s["final_samples"], "", str(s["final_denoise"]).lower()
    cfgp = C.write_shot_cfg(a.shot, ver)
    d = exr_dir(a.shot, ver, a.kind)
    key = json.dumps({"sha": C.live_sha(a.shot, ver), "w": w, "h": h, "spp": spp, "frames": frames, "dn": dn,
                      "depth": s["exr_depth"], "codec": s["exr_codec"]})
    C.prepare_dir(d, key)
    C.blender("render_passes.py", ["--cfg", cfgp, "--blend", C.blend_path(a.shot, ver), "--mode", "exr", "--out", d,
                                   "--frames", frames, "--size", f"{w}x{h}", "--samples", spp, "--denoise", dn])
    files = sorted(glob.glob(os.path.join(d, "*.exr")))
    with C.Tx(a.shot) as st:
        st["renders"].setdefault(ver, {})[a.kind] = {"dir": os.path.relpath(d, C.shot_dir(a.shot)) if not a.kind == "final" else d,
                                                     "frames": len(files), "size": [w, h], "samples": spp,
                                                     "scene_sha256": C.live_sha(a.shot, ver), "time": C.now(),
                                                     "bytes": sum(os.path.getsize(f) for f in files)}
        C.event(st, f"EXR {a.kind} rendered for {ver}: {len(files)} frames {w}x{h} @ {spp} spp")
    print(f"[pv] {len(files)} EXR frames in {d}  ({sum(os.path.getsize(f) for f in files) / 1e6:.1f} MB)")


def cmd_verify(a):
    ver = pick(a)
    d = exr_dir(a.shot, ver, a.kind)
    tag = f"{a.shot}_{ver}"
    n = len(glob.glob(os.path.join(d, "*.exr")))
    args = [d, "--cameras", os.path.join(d, f"{tag}_cameras.json"), "--frames", n, "--json", os.path.join(d, "verify_report.json")]
    plan = os.path.join(C.ver_dir(a.shot, ver), "plan.json")
    if os.path.exists(plan):
        args += ["--plan", plan]
    rc = C.run([C.tools_python(), os.path.join(C.ROOT, "tools", "exr_verify.py")] + args, check=False)
    print("[pv] verification", "PASSED" if rc == 0 else "FAILED", "- report:", os.path.join(d, "verify_report.json"))
    if rc:
        raise PVError("EXR verification failed")


# ------------------------------------------------------------------ guides
def cmd_guides(a):
    ver = pick(a)
    if a.kind == "preview":
        C.require_scene_approved(a.shot, ver)
    elif a.kind == "final":
        C.require_released(a.shot, ver)
    s = C.shot_settings(a.shot)
    d = exr_dir(a.shot, ver, a.kind)
    if not glob.glob(os.path.join(d, "*.exr")):
        raise PVError(f"no EXRs in {d}; run: python pv.py exr {a.shot} --kind {a.kind}")
    out = os.path.join(C.ver_dir(a.shot, ver), "guides_" + a.kind) if a.kind != "final" else os.path.join(C.final_dir(a.shot, ver), "guides")
    cm = C.cfg()["comfy"]
    args = [d, "--cameras", os.path.join(d, f"{a.shot}_{ver}_cameras.json"), "--out", out,
            "--ai-size", f"{cm['ai_width']}x{cm['ai_height']}", "--fps", s["fps"], "--ffmpeg", C.ffmpeg()]
    if s.get("protect"):
        args += ["--protect", ",".join(s["protect"])]
    C.tool("make_guides.py", args)
    print("[pv] guides in", out)


# ------------------------------------------------------------------ AI look preview
def vace_length(n):
    return n if (n - 1) % 4 == 0 else ((n - 1) // 4 + 1) * 4 + 1


def look_place(prov, local):
    """Where the work happens: this computer's GPU, another computer, or a cloud service."""
    return "gpu" if local else "cloud" if prov["type"] == "cloud_http" else "remote"


def cmd_look(a):
    from studio import attempts, providers as P
    ver, pid = pick(a), a.provider or "comfy_wan_vace"
    prov = P.load_providers().get(pid)
    if not prov:
        raise PVError(f"unknown provider {pid!r}; known: {sorted(P.load_providers())}")
    with attempts.running(a.shot, a.attempt, kind="look", version=ver, place=look_place(prov, P.describe(pid, prov)["local"]), provider=pid,
                          reason=a.reason, why=a.why, by=a.by, settings={"seed": a.seed, "strength": a.strength}) as rec:
        rec["result"] = _look(a, ver, rec)


def _look(a, ver, rec):
    from studio import attempts
    C.require_scene_approved(a.shot, ver)
    sys.path.insert(0, os.path.join(C.ROOT, "comfy"))
    sys.path.insert(0, os.path.join(C.ROOT, "tools"))
    from studio import providers as P
    s = C.shot_settings(a.shot)
    cm = C.cfg()["comfy"]
    provs = P.load_providers()
    pid = a.provider or "comfy_wan_vace"
    if pid not in provs:
        raise PVError(f"unknown provider {pid!r}; known: {sorted(provs)}")
    prov = provs[pid]
    ref = P.check_reference(pid, prov, a.ref)
    gdir = os.path.join(C.ver_dir(a.shot, ver), "guides_preview")
    if not os.path.exists(os.path.join(gdir, "guides.json")):
        raise PVError(f"guides missing in {gdir}; run: python pv.py guides {a.shot}")
    n = json.load(open(os.path.join(gdir, "guides.json"), encoding="utf-8"))["frames_in"]
    length = vace_length(n)
    if length > 81 and pid == "comfy_wan_vace":
        raise PVError(f"{n} frames need a {length}-frame window; Wan VACE handles at most 81 per pass and windowed continuation is not implemented")
    where = P.describe(pid, prov)
    dest = where["destination"]
    if not dest:
        raise PVError(f"provider {pid} has no valid service address; check it in Connectors")
    if not where["local"]:
        files = P.cloud_upload_manifest({"gdir": gdir, "ref": ref}, prov)
        if a.cloud_destination and a.cloud_destination != dest:
            raise PVError(f"consent was given for {a.cloud_destination}, but provider {pid} now sends to {dest}. Nothing was sent; confirm again.")
        if not a.accept_cloud_upload:
            raise PVError(f"provider {pid} needs consent: these files would leave this computer and go to {dest}: "
                          + ", ".join(f"{v['file']} ({v['bytes'] / 1e6:.1f} MB)" for v in files.values())
                          + ". Re-run with --accept-cloud-upload to confirm.")
        with C.Tx(a.shot) as st:
            C.event(st, f"cloud upload accepted by {a.by or 'unnamed user'} for provider {pid} at {dest}: " + ", ".join(v["file"] for v in files.values()))
    attempts.begun(rec)
    lid = C.reserve_look_id(a.shot, ver)
    ldir = os.path.join(C.ver_dir(a.shot, ver), "look", lid)
    os.makedirs(ldir, exist_ok=True)
    reference = _keep_reference(ref, a.shot, ldir) if ref else None
    seed = a.seed if a.seed is not None else cm["seed"]
    prompt = a.prompt or cm["positive"]
    ctx = {"shot": a.shot, "ver": ver, "lid": lid, "gdir": gdir, "ldir": ldir, "n": n, "length": length, "fps": float(s["fps"]),
           "prompt": prompt, "seed": seed, "steps": a.steps or cm["steps"], "width": cm["ai_width"], "height": cm["ai_height"],
           "ref": os.path.join(C.shot_dir(a.shot), reference["file"]) if reference else None}
    if pid == "comfy_wan_vace":
        res = _look_wan_vace(a, ctx, cm, s)
    else:
        res = P.run(pid, ctx, prov)
    pngs = res["frames"]
    if len(pngs) != n:
        raise PVError(f"the provider returned {len(pngs)} frames, expected {n}")
    fr = os.path.join(ldir, "frames")
    os.makedirs(fr, exist_ok=True)
    for i, p in enumerate(pngs, 1):
        shutil.copy2(p, os.path.join(fr, f"{i:04d}.png"))
    movie = os.path.join(ldir, f"{a.shot}_{lid}_look.mp4")
    f = C.font_arg()
    vf = (f"drawtext={f}text='{a.shot} {lid} AI LOOK  f%{{eif\\:n+{s['frame_start']}\\:d\\:4}}':x=12:y=12:fontsize=20:"
          f"fontcolor=white:box=1:boxcolor=black@0.6,format=yuv420p")
    C.run([C.ffmpeg(), "-y", "-loglevel", "error", "-framerate", s["fps"], "-i", os.path.join(fr, "%04d.png"), "-vf", vf,
           "-c:v", "libx264", "-crf", "14", "-movflags", "+faststart", movie])
    info = C.probe_movie(movie)
    settings = {"prompt": prompt, "seed": seed, "steps": ctx["steps"], "control_strength": a.strength,
                "width": cm["ai_width"], "height": cm["ai_height"], "out_frames": n, **res["settings"],
                "reference": reference}      # None: made without one. Looks made before this was recorded have no such key.
    with C.Tx(a.shot) as st:
        st["looks"][lid] = {"id": lid, "version": ver, "provider": pid, "scene_sha256": C.live_sha(a.shot, ver), "time": C.now(),
                            "movie": os.path.relpath(movie, C.shot_dir(a.shot)).replace("\\", "/"),
                            "movie_sha256": C.sha256_file(movie), "frames": info["frames"], "size": info["size"],
                            "guides_sha256": {k: C.sha256_file(os.path.join(gdir, k)) for k in ("guide_depth.mp4", "guide_mask.mp4")},
                            "settings": settings}
        C.event(st, f"look {lid} generated by {pid} ({info['frames']} frames {info['size'][0]}x{info['size'][1]}, seed {seed})")
    print(f"\n[pv] look preview: {movie}\n     approve: python pv.py approve {a.shot} {ver} --gate look --look {lid} --by \"<director>\"")
    return lid


def _keep_reference(ref, shot, ldir):
    """Keep the exact still with the look: the original may be edited or moved later. The hash in the name stops
    parallel looks with same-named stills from overwriting each other in ComfyUI's input folder."""
    tmp = os.path.join(ldir, "reference.tmp")
    shutil.copyfile(ref, tmp)
    sha = C.sha256_file(tmp)
    dst = os.path.join(ldir, f"reference_{sha[:16]}{os.path.splitext(ref)[1].lower()}")
    os.replace(tmp, dst)
    return {"name": os.path.basename(ref), "file": os.path.relpath(dst, C.shot_dir(shot)).replace("\\", "/"), "sha256": sha}


def _look_wan_vace(a, ctx, cm, s):
    sys.path.insert(0, os.path.join(C.ROOT, "comfy"))
    import build_workflow as B
    from comfy_client import Comfy
    c = Comfy(cm["url"])
    if not c.alive():
        raise PVError(f"ComfyUI is not reachable at {cm['url']}. Start it, then run this command again (state is unchanged).")
    gdir = ctx["gdir"]
    settings = {"unet": cm["unet"], "weight_dtype": cm["weight_dtype"], "clip": cm["clip"], "vae": cm["vae"],
                "width": ctx["width"], "height": ctx["height"], "length": ctx["length"], "out_frames": ctx["n"], "fps": ctx["fps"],
                "steps": ctx["steps"], "cfg": cm["cfg"], "seed": ctx["seed"], "positive": ctx["prompt"], "control_strength": a.strength,
                "reference_image": "", "prefix": f"pv/{a.shot}/{ctx['lid']}"}
    sub = f"pv/{a.shot}_{ctx['ver']}"
    if ctx["ref"]:
        settings["reference_image"] = c.upload(ctx["ref"], sub)
    settings["guide_video"] = c.upload(os.path.join(gdir, "guide_depth.mp4"), sub)
    settings["mask_video"] = c.upload(os.path.join(gdir, "guide_mask.mp4"), sub)
    graph = B.vace_graph(settings)
    miss = c.missing_models(graph)
    if miss:
        print("[pv] ComfyUI is missing these (nothing was queued):")
        for nid, cls, inp, val in miss:
            print(f"     node {nid} {cls}.{inp} = {val}")
        print("     download list and sizes: docs/MODELS.md (or the app: Connectors -> ComfyUI -> models)")
        raise PVError("models/nodes missing on the ComfyUI server")
    json.dump(graph, open(os.path.join(ctx["ldir"], "graph.api.json"), "w"), indent=1)
    pid = c.queue(graph)
    print(f"[pv] queued {pid}; waiting (the 14B model needs minutes per window on a 16 GB card)")
    entry = c.wait(pid, on_tick=lambda t: print(f"\r[pv] {t:5.0f}s", end="", flush=True))
    got = c.download(entry, os.path.join(ctx["ldir"], "comfy_out"))
    return {"frames": sorted(g for g in got if g.lower().endswith(".png")),
            "settings": {k: v for k, v in settings.items() if k not in ("guide_video", "mask_video", "reference_image", "prefix")}}


def cmd_crop(a):
    """Pixel-level crop of one look variant next to the CG blockout, side by side, at native pixels (shown 2x, nearest neighbour).
    This judges detail at the AI preview's own resolution (e.g. 960x540). It is NOT a 4K check: that needs the final render."""
    ver = pick(a)
    st = C.load_state(a.shot)
    l = st["looks"].get(a.look)
    if not l or l["version"] != ver:
        raise PVError(f"unknown look {a.look} for {ver}")
    bo = st["blockouts"].get(ver)
    if not bo:
        raise PVError(f"no blockout movie for {ver}")
    lw, lh = l["size"]
    if a.box:
        try:
            x, y, w, h = (int(v) for v in a.box.split(","))
        except ValueError:
            raise PVError("--box is x,y,w,h in pixels of the look movie, e.g. 240,135,480,270")
    else:
        w, h = (lw // 2) // 2 * 2, (lh // 2) // 2 * 2
        x, y = (lw - w) // 2, (lh - h) // 2
    if w < 16 or h < 16 or x < 0 or y < 0 or x + w > lw or y + h > lh:
        raise PVError(f"box {x},{y},{w},{h} must lie inside the {lw}x{lh} look movie and be at least 16x16")
    w, h = w // 2 * 2, h // 2 * 2
    out = os.path.join(os.path.dirname(os.path.join(C.shot_dir(a.shot), l["movie"])), "crop_pixel.mp4")
    flt = (f"[0:v]scale={lw}:{lh}:flags=bicubic,crop={w}:{h}:{x}:{y},scale={2*w}:{2*h}:flags=neighbor[a];"
           f"[1:v]crop={w}:{h}:{x}:{y},scale={2*w}:{2*h}:flags=neighbor[b];[a][b]hstack=inputs=2,format=yuv420p")
    r = subprocess.run([C.ffmpeg(), "-y", "-v", "error", "-i", os.path.join(C.shot_dir(a.shot), bo["movie"]),
                        "-i", os.path.join(C.shot_dir(a.shot), l["movie"]), "-filter_complex", flt,
                        "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", out], capture_output=True, text=True)
    if r.returncode or not os.path.exists(out):
        raise PVError("ffmpeg failed: " + r.stderr[-400:])
    json.dump({"look": a.look, "box": [x, y, w, h], "source_size": [lw, lh], "left": "CG blockout", "right": "AI look"},
              open(out + ".json", "w"))
    with C.Tx(a.shot) as st2:
        C.event(st2, f"pixel crop made for {a.look}: box {x},{y},{w},{h}")
    print(f"[pv] crop: {out}  (left: CG blockout, right: look; native pixels shown at 2x; judges {lw}x{lh} detail, not 4K)")


# ------------------------------------------------------------------ review commands
def cmd_note(a):
    nid = C.add_note(a.shot, a.version, a.frames, a.text, [x for x in (a.change or "").split(",") if x], a.by)
    print(f"[pv] saved {nid}. It is open and blocks approval of {a.version} until resolved:  python pv.py resolve {a.shot} {nid} --in <new version>")


def cmd_resolve(a):
    C.resolve_note(a.shot, a.note_id, a.in_ver)
    print("[pv] ok")


def cmd_approve(a):
    r = C.approve(a.shot, a.version or C.latest(a.shot), a.gate, a.by, a.ignore_notes, getattr(a, "look", None))
    print(f"[pv] {a.gate} gate approved for {r['version']} by {r['by']} (scene sha {r['scene_sha256'][:12]}, preview sha {r['preview_sha256'][:12]})")
    if r.get("ignored_notes"):
        print("[pv] approved over open note(s): " + ", ".join(r["ignored_notes"]))


def cmd_revoke(a):
    print("[pv] revoked", C.revoke(a.shot, a.version or C.latest(a.shot), a.gate, a.by), "approval(s)")


def cmd_status(a):
    st = C.load_state(a.shot)
    vs = C.versions(a.shot)
    if not vs:
        print(f"{a.shot}: no versions. python pv.py init {a.shot}")
        return
    for v in ([a.version] if a.version else vs):
        g = C.gate_status(a.shot, v, st)
        print(f"{a.shot} {v}  scene sha {str(g['scene_sha256'])[:12]}")
        print(f"   gate 1 scene : {g['scene'].get('state')}" + (f"  - {g['scene']['detail']}" if g['scene'].get("detail") else ""))
        print(f"   gate 2 look  : {g['look'].get('state')}" + (f"  - {g['look']['detail']}" if g['look'].get("detail") else ""))
        print(f"   open notes   : {g['open_notes']}")
        for gate in ("scene", "look"):
            over = g[gate].get("approval", {}).get("ignored_notes")
            if over:
                print(f"   {gate} was approved over open note(s): {', '.join(over)}")
        r = st["renders"].get(v, {})
        for k, x in r.items():
            print(f"   exr {k:8s}: {x['frames']} frames {x['size'][0]}x{x['size'][1]} @ {x['samples']} spp, {x['bytes'] / 1e6:.0f} MB")
        print(f"   RELEASED for final render: {'YES' if g['released'] else 'NO - ' + '; '.join(g['reasons'])}")
    for n in st["notes"]:
        print(f"   {n['id']} [{n['status']}] {n['version']} f{n['frame_start']}-{n['frame_end']}: {n['text']}")


def cmd_review(a):
    import review_server
    review_server.serve(a.shot, a.port, a.open)


# ------------------------------------------------------------------ final
def cmd_final(a):
    ver = pick(a)
    g = C.require_released(a.shot, ver)           # raises unless both approvals match the files on disk
    s = C.shot_settings(a.shot)
    smp = C.load_state(a.shot)["renders"].get(ver, {}).get("sample")
    est = ""
    if smp:
        per_px = smp["bytes"] / smp["frames"] / (smp["size"][0] * smp["size"][1])
        est = f"~{per_px * s['final_w'] * s['final_h'] * (s['frame_end'] - s['frame_start'] + 1) / 1e9:.0f} GB of EXR (extrapolated from the sample)"
    print(f"[pv] {a.shot} {ver} is released by {g['scene']['approval']['by']} (scene) and {g['look']['approval']['by']} (look).")
    print(f"[pv] plan: EXR {s['final_w']}x{s['final_h']} @ {s['final_samples']} spp -> {est}; verify; guides; AI at "
          f"{C.cfg()['comfy']['ai_width']}x{C.cfg()['comfy']['ai_height']} with the approved look settings; upscale to {s['final_w']}x{s['final_h']}")
    q, n = g["sequence"], s["frame_end"] - s["frame_start"] + 1
    if q and q["frames"]["count"] != n:
        print(f"[pv] WARNING: this renders {n} frames, but sequence {q['id']} has {q['frames']['count']} for {q['number']}.")
    if not a.confirm:
        print("[pv] dry run. Add --confirm to start.")
        return
    from studio import attempts
    with attempts.running(a.shot, a.attempt, kind="final", version=ver, place="render", reason=a.reason, why=a.why, by=a.by) as rec:
        attempts.begun(rec)
        cmd_exr(argparse.Namespace(shot=a.shot, version=ver, kind="final"))
        cmd_verify(argparse.Namespace(shot=a.shot, version=ver, kind="final"))
        cmd_guides(argparse.Namespace(shot=a.shot, version=ver, kind="final"))
    print("[pv] final EXRs and guides are done. Re-running the AI pass on the final guides with the approved look settings "
          "and the 4K upscale are the remaining steps (see README: 'Final'); they were not run in the test build.")


def cmd_sequence_edit(a):
    from studio import sequences
    sequences.scan_edit(a.sequence, a.edit)


def cmd_sequence_plate(a):
    from studio import sequences
    sequences.scan_plate(a.sequence, a.uid, a.plate)


def cmd_sequence_review(a):
    from studio import review
    review.build(a.sequence, a.a, a.b)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="path to pixelverse.toml")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, ver=True, **kw):
        p = sp.add_parser(name, **kw)
        p.add_argument("shot")
        if ver:
            p.add_argument("version", nargs="?")
        p.set_defaults(fn=fn)
        return p

    def why(p):
        p.add_argument("--reason", choices=["first", "note", "description", "check", "fault", "other"], help="why this is made, kept with the attempt")
        p.add_argument("--why", help="details, for example the note's number")

    p = add("init", cmd_init, ver=False)
    p.add_argument("--blend", help="Route A: existing .blend to register")
    p.add_argument("--plan", help="Route B: plan JSON for the scene builder")
    p = add("import", cmd_import, ver=False)
    p.add_argument("--src", required=True, help=".fbx / .abc / .usd / .usda / .usdc / .usdz exported from Maya, Houdini or Unreal")
    p.add_argument("--meters-per-unit", type=float, default=0.0, help="e.g. 0.01 when the export is in centimetres")
    p.add_argument("--plate-size", default="", help="live-action plate size, e.g. 3840x2160: warns if its aspect differs from the shot's")
    add("inspect", cmd_inspect)
    p = add("revise", cmd_revise, ver=False)
    p.add_argument("--from", dest="src")
    p = sp.add_parser("compare")
    p.add_argument("shot"); p.add_argument("old"); p.add_argument("new"); p.set_defaults(fn=cmd_compare)
    p = add("crop", cmd_crop)
    p.add_argument("--look", required=True)
    p.add_argument("--box", help="x,y,w,h in pixels of the look movie (default: centre half)")
    add("blockout", cmd_blockout)
    p = add("exr", cmd_exr)
    p.add_argument("--kind", choices=["sample", "preview", "final"], default="preview")
    why(p)
    p.add_argument("--by")
    p = add("verify", cmd_verify)
    p.add_argument("--kind", choices=["sample", "preview", "final"], default="sample")
    p = add("guides", cmd_guides)
    p.add_argument("--kind", choices=["sample", "preview", "final"], default="preview")
    p = add("look", cmd_look)
    p.add_argument("--ref", help="approved still to use as look reference")
    p.add_argument("--provider", help="AI provider id (default comfy_wan_vace); see Connectors -> AI in the app")
    p.add_argument("--accept-cloud-upload", action="store_true", help="confirm that the listed files may leave this computer")
    p.add_argument("--cloud-destination", help="address the consent was given for; refused if the provider now sends elsewhere")
    p.add_argument("--by", help="who asked for it, and confirmed the upload if there is one")
    why(p)
    p.add_argument("--attempt", help=argparse.SUPPRESS)
    p.add_argument("--prompt"); p.add_argument("--seed", type=int); p.add_argument("--steps", type=int)
    p.add_argument("--strength", type=float, default=1.0, help="how tightly the AI follows the guide")
    p = sp.add_parser("note")
    p.add_argument("shot"); p.add_argument("version")
    p.add_argument("--frames", required=True, help="24 or 24-48"); p.add_argument("--text", required=True)
    p.add_argument("--change", help="comma list of elements this note allows to change: " + ",".join(C.CHANGE_GROUPS))
    p.add_argument("--by", default="director"); p.set_defaults(fn=cmd_note)
    p = sp.add_parser("resolve")
    p.add_argument("shot"); p.add_argument("note_id"); p.add_argument("--in", dest="in_ver", required=True); p.set_defaults(fn=cmd_resolve)
    for nm, fn in (("approve", cmd_approve), ("revoke", cmd_revoke)):
        p = add(nm, fn)
        p.add_argument("--gate", choices=["scene", "look"], required=True)
        p.add_argument("--by", required=True, help="director's name")
        if nm == "approve":
            p.add_argument("--ignore-notes", action="store_true")
            p.add_argument("--look", help="look variant id to approve (e.g. v001-look002)")
    add("status", cmd_status)
    p = add("review", cmd_review, ver=False)
    p.add_argument("--port", type=int, default=8765); p.add_argument("--open", action="store_true")
    p = sp.add_parser("sequence-edit", help="read a rough edit registered in the app")
    p.add_argument("sequence"); p.add_argument("edit"); p.set_defaults(fn=cmd_sequence_edit)
    p = sp.add_parser("sequence-plate", help="read a plate registered in the app")
    p.add_argument("sequence"); p.add_argument("uid"); p.add_argument("plate"); p.set_defaults(fn=cmd_sequence_plate)
    p = sp.add_parser("sequence-review", help="make the small before and after previews of a sequence")
    p.add_argument("sequence"); p.add_argument("a", help="before: plate, edit, blockout, look or approved"); p.add_argument("b", help="after, from the same list")
    p.set_defaults(fn=cmd_sequence_review)
    p = add("final", cmd_final)
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--by", help="who asked for it")
    why(p)
    p.add_argument("--attempt", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.config:
        C.load_config(a.config)
    try:
        a.fn(a)
    except PVError as e:
        print(f"[pv] ERROR: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
