"""Render a shot version through the shot camera.

  --mode blockout : low-sample preview PNGs with burned-in frame number + shot/version ID
  --mode exr      : scene-linear multilayer OpenEXR with the full pass set

Resumable (existing frames are skipped), frame list can be a range or a list:
  --frames 1-48      --frames 1,24,48
usage: --cfg shot_config.json --blend scene.blend --mode exr --out outdir [--frames 1-3] [--size 960x540]
"""
import json
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pv_common as pv  # noqa: E402


def parse_frames(txt, lo, hi):
    if not txt:
        return list(range(lo, hi + 1))
    out = []
    for part in txt.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def blockout_viewport_colours():
    """Workbench cannot read shader nodes. Give every material a viewport colour that
    approximates it, in memory only (the saved .blend is not touched)."""
    for m in bpy.data.materials:
        col = None
        if m.use_nodes and m.node_tree:
            for n in m.node_tree.nodes:
                if n.bl_idname == "ShaderNodeEmission":
                    col = list(n.inputs["Color"].default_value)
                    break
            if col is None:
                for n in m.node_tree.nodes:
                    if n.bl_idname == "ShaderNodeBsdfPrincipled" and not n.inputs["Base Color"].is_linked:
                        col = list(n.inputs["Base Color"].default_value)
                    elif n.bl_idname == "ShaderNodeTexBrick":
                        col = list(n.inputs["Color1"].default_value)
                    elif n.bl_idname == "ShaderNodeValToRGB":
                        c0, c1 = n.color_ramp.elements[0].color, n.color_ramp.elements[-1].color
                        col = [(a + b) / 2 for a, b in zip(c0, c1)]
                    if col is not None:
                        break
            if col is None:
                for n in m.node_tree.nodes:
                    if n.bl_idname == "ShaderNodeBsdfGlass":
                        col = [0.6, 0.8, 0.9, 1.0]
        m.diffuse_color = (col or [0.5, 0.5, 0.5, 1.0])[:3] + [1.0]


def main():
    def extra(p):
        p.add_argument("--blend", required=True)
        p.add_argument("--mode", choices=["blockout", "exr"], required=True)
        p.add_argument("--out", required=True)
        p.add_argument("--frames", default="")
        p.add_argument("--size", default="")
        p.add_argument("--samples", type=int, default=0)
        p.add_argument("--denoise", default="")
        p.add_argument("--save-prepared", default="", help="save the pass-prepared copy of the scene here")

    ns = pv.parse(extra)
    cfg = pv.load_cfg(ns.cfg)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(ns.blend))
    scene = bpy.context.scene
    vl = bpy.context.view_layer
    if scene.camera is None:
        raise SystemExit("[pv] no active camera in scene")

    device = pv.apply_render_settings(scene, cfg, "blockout" if ns.mode == "blockout" else "exr")
    if ns.size:
        w, h = ns.size.lower().split("x")
        scene.render.resolution_x, scene.render.resolution_y = int(w), int(h)
    if ns.samples:
        scene.cycles.samples = ns.samples
    if ns.denoise != "":
        scene.cycles.use_denoising = ns.denoise.lower() in ("1", "true", "yes")
    scene.frame_start, scene.frame_end = int(cfg["frame_start"]), int(cfg["frame_end"])
    frames = parse_frames(ns.frames, scene.frame_start, scene.frame_end)
    os.makedirs(ns.out, exist_ok=True)
    tag = f"{cfg['shot']}_{cfg['version']}"
    rd = scene.render
    manifest = {"shot": cfg["shot"], "version": cfg["version"], "mode": ns.mode, "device": device,
                "blender": bpy.app.version_string, "frames": frames,
                "resolution": [rd.resolution_x, rd.resolution_y], "samples": scene.cycles.samples,
                "denoise": scene.cycles.use_denoising, "seed": scene.cycles.seed, "per_frame_seconds": {}}

    if ns.mode == "blockout":
        engine = cfg.get("blockout_engine", "WORKBENCH").upper()
        if engine == "WORKBENCH":
            rd.engine = "BLENDER_WORKBENCH"
            sh = scene.display.shading
            sh.light, sh.color_type = "STUDIO", "MATERIAL"
            sh.show_shadows, sh.show_cavity, sh.show_object_outline = True, True, True
            scene.display.render_aa = "8"
            blockout_viewport_colours()
            pv.set_view_transform(scene, "Standard")
            manifest["device"] = "WORKBENCH (viewport renderer)"
        else:
            pv.set_view_transform(scene, "AgX")
        rd.image_settings.file_format = "PNG"
        rd.image_settings.color_mode = "RGB"
        rd.image_settings.color_depth = "8"
        rd.use_stamp = True
        for a in ("use_stamp_date", "use_stamp_time", "use_stamp_render_time", "use_stamp_camera", "use_stamp_lens",
                  "use_stamp_scene", "use_stamp_marker", "use_stamp_filename", "use_stamp_memory", "use_stamp_hostname",
                  "use_stamp_frame_range", "use_stamp_sequencer_strip", "use_stamp_labels"):
            if hasattr(rd, a):
                setattr(rd, a, False)
        rd.use_stamp_frame = True
        rd.use_stamp_note = True
        rd.stamp_note_text = f"{cfg['shot']} {cfg['version']} BLOCKOUT"
        rd.stamp_font_size = max(14, rd.resolution_x // 60)
        rd.use_stamp_labels = False
        pattern = os.path.join(ns.out, tag + "_blockout_####")
    else:
        rd.use_stamp = False
        rd.image_settings.file_format = "OPEN_EXR_MULTILAYER"
        rd.image_settings.color_depth = str(cfg.get("exr_depth", "32"))
        rd.image_settings.exr_codec = cfg.get("exr_codec", "ZIP")
        rd.image_settings.color_mode = "RGBA"
        # Data passes must not be display-transformed: EXR is written scene-linear, no view transform.
        groups = {o.lightgroup for o in scene.objects if o.lightgroup}
        if scene.world and scene.world.lightgroup:
            groups.add(scene.world.lightgroup)
        has_vol = any(o.type == "VOLUME" for o in scene.objects) or any(
            n.bl_idname in ("ShaderNodeVolumeScatter", "ShaderNodeVolumeAbsorption", "ShaderNodePrincipledVolume")
            for m in bpy.data.materials if m.use_nodes and m.node_tree for n in m.node_tree.nodes)
        pv.enable_passes(scene, vl, sorted(groups), have_volume=has_vol)
        patched, skipped = pv.inject_basecolor_aov()
        manifest["basecolor_aov"] = {"patched": patched, "skipped_no_principled": skipped}
        manifest["lightgroups"] = {g: sorted(o.name for o in scene.objects if o.lightgroup == g) +
                                   (["<world>"] if scene.world and scene.world.lightgroup == g else []) for g in sorted(groups)}
        manifest["volume_passes"] = has_vol
        manifest["exr"] = {"depth": rd.image_settings.color_depth, "codec": rd.image_settings.exr_codec,
                           "layer": vl.name, "colour": "scene-linear (Blender working space), no view transform"}
        manifest["coordinate_spaces"] = {
            "Position": "world space, Blender axes (X right, Y forward, Z up), scene units (metres)",
            "Normal": "world space, unit vectors, Blender axes",
            "Depth.Z": "camera space distance along view axis (metres); background = 1e10",
            "Vector": "screen-space pixels, RG = previous->current, BA = current->next",
        }
        pattern = os.path.join(ns.out, tag + "_####")
        if ns.save_prepared:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(ns.save_prepared), copy=True, compress=True)

    cams = pv.camera_samples(scene, scene.camera, frames)
    for f in frames:
        scene.frame_set(f)
        stem = pattern.replace("####", f"{f:04d}")
        rd.filepath = stem
        probe = stem + (".png" if ns.mode == "blockout" else ".exr")
        if os.path.exists(probe) and os.path.getsize(probe) > 0:
            print(f"[pv] frame {f} exists, skipping")
            continue
        t0 = time.time()
        bpy.ops.render.render(write_still=True)
        dt = time.time() - t0
        manifest["per_frame_seconds"][str(f)] = round(dt, 2)
        print(f"[pv] {ns.mode} frame {f} done in {dt:.1f}s", flush=True)

    with open(os.path.join(ns.out, f"{tag}_{ns.mode}_render.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    with open(os.path.join(ns.out, f"{tag}_cameras.json"), "w", encoding="utf-8") as fh:
        json.dump({"resolution": [rd.resolution_x, rd.resolution_y], "frames": cams}, fh)
    print("[pv] render complete:", ns.out)


main()
