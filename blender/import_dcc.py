"""Turn a scene exported from Maya, Houdini or Unreal into a PixelVerse-ready .blend (Route A, from FBX / Alembic / USD).

usage: --cfg shot_config.json --src scene.(fbx|abc|usd|usda|usdc|usdz) --out SH020_v001.blend [--meters-per-unit 1.0]

What it does: imports geometry, cameras, lights and animation; sets Cycles, frame range and fps from the config
(or from the file's animation if the config range does not fit); adds a camera and a neutral world when the file has none;
then writes <out>.import_report.json with every decision and warning. It never invents animation.
Units and axes are the usual trap: the report says what the importer assumed.
"""
import json
import os
import sys

import bpy
import mathutils

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pv_common as pv  # noqa: E402


def main():
    ns = pv.parse(lambda p: (p.add_argument("--src", required=True), p.add_argument("--out", required=True),
                             p.add_argument("--meters-per-unit", type=float, default=0.0),
                             p.add_argument("--plate-size", default="")))
    cfg = pv.load_cfg(ns.cfg)
    warn, notes = [], []
    bpy.ops.wm.read_factory_settings(use_empty=True)
    src = os.path.abspath(ns.src)
    ext = os.path.splitext(src)[1].lower()
    scene = bpy.context.scene
    before = set(bpy.data.objects)
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=src, use_anim=True, automatic_bone_orientation=False)
        notes.append("FBX importer: axes converted to Blender (Z up); unit scale follows the file's unit setting")
    elif ext == ".abc":
        bpy.ops.wm.alembic_import(filepath=src, set_frame_range=True, always_add_cache_reader=False)
        notes.append("Alembic carries no materials: assign them in Blender or use USD")
    elif ext in (".usd", ".usda", ".usdc", ".usdz"):
        bpy.ops.wm.usd_import(filepath=src, import_cameras=True, import_lights=True, import_materials=True, set_frame_range=True)
    else:
        raise SystemExit(f"unsupported format {ext}; use .fbx, .abc, .usd/.usda/.usdc/.usdz")
    new = [o for o in bpy.data.objects if o not in before]
    if not new:
        raise SystemExit("nothing was imported from " + src)
    meshes = [o for o in new if o.type == "MESH"]
    cams = [o for o in new if o.type == "CAMERA"]
    lights = [o for o in new if o.type == "LIGHT"]

    # scale: report bounding size, optionally correct with --meters-per-unit
    if ns.meters_per_unit and ns.meters_per_unit != 1.0:
        for o in new:
            if o.parent is None:
                o.scale *= ns.meters_per_unit
                o.location *= ns.meters_per_unit
        notes.append(f"scaled root objects by {ns.meters_per_unit}")
    pts = [o.matrix_world @ mathutils.Vector(c) for o in meshes for c in o.bound_box]
    size = [round(max(p[i] for p in pts) - min(p[i] for p in pts), 3) for i in range(3)] if pts else None
    if size and max(size) > 2000:
        warn.append(f"the scene is {max(size):.0f} units across: probably centimetres. Re-run with --meters-per-unit 0.01")
    if size and max(size) < 0.2:
        warn.append(f"the scene is only {max(size):.3f} units across: probably metres exported as something else; check units")

    # frame range
    fs, fe = cfg["frame_start"], cfg["frame_end"]
    scene.render.fps = int(cfg["fps"])
    anim = [o for o in new if o.animation_data and o.animation_data.action]
    rng = None
    if anim:
        lo = min(int(a.frame_range[0]) for o in anim for a in [o.animation_data.action])
        hi = max(int(a.frame_range[1]) for o in anim for a in [o.animation_data.action])
        rng = [lo, hi]
        if lo > fs or hi < fe:
            warn.append(f"animation in the file covers frames {lo}-{hi} but the shot asks for {fs}-{fe}; frame range follows the file")
            fs, fe = lo, hi
    elif ext == ".abc":
        fs, fe = scene.frame_start, scene.frame_end
    scene.frame_start, scene.frame_end = fs, fe

    # camera
    if not cams:
        warn.append("no camera in the file: added a default camera looking at the scene centre. Replace it with the real shot camera.")
        c = bpy.data.objects.new("PV_DefaultCamera", bpy.data.cameras.new("PV_DefaultCamera"))
        scene.collection.objects.link(c)
        ctr = sum((o.matrix_world.translation for o in meshes), mathutils.Vector()) / max(1, len(meshes))
        c.location = ctr + mathutils.Vector((0, -max(size or [10]) * 1.5, max(size or [10]) * 0.4))
        c.rotation_euler = (ctr - c.location).to_track_quat("-Z", "Y").to_euler()
        cams = [c]
    scene.camera = cams[0]
    if len(cams) > 1:
        warn.append(f"{len(cams)} cameras found; using {cams[0].name}. Others: {[c.name for c in cams[1:]]}")
    # solved-camera report (live-action shots): lens, sensor, animation, and whether the plate and the shot have the same aspect
    cam = cams[0]
    cd = cam.data
    keys = sorted({int(k.co[0]) for fc in (cam.animation_data.action.fcurves if cam.animation_data and cam.animation_data.action else [])
                   for k in fc.keyframe_points})
    camrep = {"name": cam.name, "lens_mm": round(cd.lens, 3), "sensor_width_mm": round(cd.sensor_width, 3), "sensor_fit": cd.sensor_fit,
              "shift": [round(cd.shift_x, 4), round(cd.shift_y, 4)], "keyframes": len(keys), "key_range": [keys[0], keys[-1]] if keys else None}
    if fe > fs and not keys and cam.name != "PV_DefaultCamera":
        warn.append(f"camera {cam.name} has no animation keys but the shot has {fe - fs + 1} frames: a solved camera should be keyed on every frame")
    if keys and (keys[0] > fs or keys[-1] < fe):
        warn.append(f"camera keys cover frames {keys[0]}-{keys[-1]} but the shot is {fs}-{fe}")
    if ns.plate_size:
        try:
            pw, ph = (int(v) for v in ns.plate_size.lower().split("x"))
            if abs(pw / ph - cfg["preview_w"] / cfg["preview_h"]) > 0.01:
                warn.append(f"the plate is {pw}x{ph} (aspect {pw / ph:.3f}) but the shot renders {cfg['preview_w']}x{cfg['preview_h']} "
                            f"(aspect {cfg['preview_w'] / cfg['preview_h']:.3f}): set the preview and final size in the shot settings to the plate's aspect, "
                            "otherwise the render will not line up with the plate")
        except ValueError:
            warn.append("--plate-size should look like 3840x2160; ignored")
    notes.append("lens and sensor come from the file; check them against the camera report (sensor size and sensor fit are the usual mismatch with a tracker)")
    # world / light
    if not scene.world:
        scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    if not lights:
        bg = scene.world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Color"].default_value = (0.5, 0.5, 0.5, 1)
            bg.inputs["Strength"].default_value = 1.0
        warn.append("no lights in the file: a neutral grey world light was added so the scene is not black. Light it properly before the look step.")
    scene.render.engine = "CYCLES"
    scene.render.resolution_x, scene.render.resolution_y = cfg["preview_w"], cfg["preview_h"]
    scene.render.resolution_percentage = 100
    if not bpy.data.filepath:
        pass
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(ns.out))
    rep = {"source": src, "format": ext, "imported_objects": len(new), "meshes": len(meshes), "cameras": [c.name for c in cams],
           "lights": len(lights), "materials": len(bpy.data.materials), "scene_size_units": size, "animation_range_in_file": rng,
           "frame_range_set": [fs, fe], "fps": cfg["fps"], "camera": camrep, "notes": notes, "warnings": warn}
    json.dump(rep, open(os.path.abspath(ns.out) + ".import_report.json", "w"), indent=1)
    print(json.dumps(rep, indent=1))


main()
