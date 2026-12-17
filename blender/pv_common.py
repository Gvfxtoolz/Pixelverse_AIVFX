"""Shared helpers for PixelVerse Blender scripts (Blender 4.5 LTS, Cycles).

Runs two ways, same code:
  * inside Blender:   blender -b scene.blend --python script.py -- --cfg shot_config.json ...
  * bpy as a module:  python script.py --cfg shot_config.json ...
"""
import argparse
import hashlib
import json
import os
import sys

import bpy

def script_args():
    argv = sys.argv
    argv = argv[argv.index("--") + 1:] if "--" in argv else argv[1:]
    return argv


def load_cfg(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------- device
def configure_device(scene, want):
    """Return the device actually used. Falls back to CPU and says so."""
    scene.cycles.device = "CPU"
    if str(want).upper() != "GPU":
        return "CPU"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
        except Exception:
            continue
        devs = [d for d in prefs.devices if d.type == backend]
        if devs:
            for d in prefs.devices:
                d.use = d.type == backend
            scene.cycles.device = "GPU"
            return backend
    print("[pv] WARNING: GPU requested but no Cycles GPU backend found; using CPU")
    return "CPU"


# ----------------------------------------------------------------------------- render
def apply_render_settings(scene, cfg, kind):
    """kind: 'blockout' | 'exr'"""
    r = scene.render
    scene.render.engine = "CYCLES"
    scene.frame_start = int(cfg["frame_start"])
    scene.frame_end = int(cfg["frame_end"])
    r.fps = int(cfg["fps"])
    r.fps_base = 1.0
    r.use_motion_blur = False  # required for clean motion vectors; add blur in comp if wanted
    r.film_transparent = bool(cfg.get('film_transparent', False)) and kind == 'exr'   # alpha for 3D elements placed over a plate
    if kind == "blockout":
        r.resolution_x, r.resolution_y = int(cfg["preview_w"]), int(cfg["preview_h"])
        scene.cycles.samples = int(cfg["blockout_samples"])
        scene.cycles.use_denoising = True
    else:
        r.resolution_x, r.resolution_y = int(cfg["exr_w"]), int(cfg["exr_h"])
        scene.cycles.samples = int(cfg["exr_samples"])
        scene.cycles.use_denoising = bool(cfg.get("exr_denoise", False))
    r.resolution_percentage = 100
    scene.cycles.seed = int(cfg.get("seed", 0))
    scene.cycles.use_animated_seed = False  # same noise pattern every frame: steadier guides
    scene.cycles.use_adaptive_sampling = False  # constant cost per frame, comparable passes
    scene.cycles.max_bounces = int(cfg.get("max_bounces", 8))
    used = configure_device(scene, cfg.get("device", "CPU"))
    return used


def set_view_transform(scene, name="AgX"):
    try:
        scene.view_settings.view_transform = name
    except Exception:
        scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.display_settings.display_device = "sRGB"


# ----------------------------------------------------------------------------- passes
def enable_passes(scene, view_layer, lightgroups, have_volume=False):
    vl = view_layer
    vl.use_pass_combined = True
    vl.use_pass_z = True
    vl.use_pass_normal = True
    vl.use_pass_position = True
    vl.use_pass_vector = True
    vl.use_pass_diffuse_direct = True
    vl.use_pass_diffuse_indirect = True
    vl.use_pass_diffuse_color = True
    vl.use_pass_glossy_direct = True
    vl.use_pass_glossy_indirect = True
    vl.use_pass_glossy_color = True
    vl.use_pass_transmission_direct = True
    vl.use_pass_transmission_indirect = True
    vl.use_pass_transmission_color = True
    vl.use_pass_emit = True
    vl.use_pass_environment = True
    vl.cycles.use_pass_volume_direct = bool(have_volume)
    vl.cycles.use_pass_volume_indirect = bool(have_volume)
    vl.use_pass_cryptomatte_object = True
    vl.use_pass_cryptomatte_material = True
    vl.use_pass_cryptomatte_asset = True
    vl.pass_cryptomatte_depth = 6
    vl.cycles.denoising_store_passes = True
    # Light groups
    existing = {lg.name for lg in vl.lightgroups}
    for name in lightgroups:
        if name not in existing:
            vl.lightgroups.add(name=name)
    # Material base-colour AOV
    if "BaseColor" not in {a.name for a in vl.aovs}:
        a = vl.aovs.add()
        a.name = "BaseColor"
        a.type = "COLOR"


def inject_basecolor_aov():
    """Add an AOV Output node named BaseColor to every node-based material that has a
    Principled BSDF. Idempotent. Returns (patched, skipped) material names."""
    patched, skipped = [], []
    for mat in bpy.data.materials:
        if not mat.use_nodes or mat.node_tree is None:
            skipped.append(mat.name)
            continue
        nt = mat.node_tree
        if any(n.bl_idname == "ShaderNodeOutputAOV" and n.aov_name == "BaseColor" for n in nt.nodes):
            patched.append(mat.name)
            continue
        pr = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if pr is None:
            skipped.append(mat.name)
            continue
        aov = nt.nodes.new("ShaderNodeOutputAOV")
        aov.aov_name = "BaseColor"
        aov.location = (pr.location.x + 320, pr.location.y - 420)
        bc = pr.inputs["Base Color"]
        if bc.is_linked:
            nt.links.new(bc.links[0].from_socket, aov.inputs["Color"])
        else:
            aov.inputs["Color"].default_value = bc.default_value
        patched.append(mat.name)
    return patched, skipped


def assign_lightgroup(obj, name):
    obj.lightgroup = name


# ----------------------------------------------------------------------------- misc
def camera_samples(scene, cam, frames):
    """Per-frame camera matrices and intrinsics, for alignment checks and guides."""
    out = {}
    for f in frames:
        scene.frame_set(f)
        m = cam.matrix_world
        out[str(f)] = {
            "matrix_world": [list(map(float, row)) for row in m],
            "lens": float(cam.data.lens),
            "sensor_width": float(cam.data.sensor_width),
            "sensor_fit": cam.data.sensor_fit,
            "shift_x": float(cam.data.shift_x),
            "shift_y": float(cam.data.shift_y),
            "clip_start": float(cam.data.clip_start),
            "clip_end": float(cam.data.clip_end),
        }
    return out


def parse(parser_extra=None):
    p = argparse.ArgumentParser()
    p.add_argument("--cfg", required=True)
    if parser_extra:
        parser_extra(p)
    return p.parse_args(script_args())
