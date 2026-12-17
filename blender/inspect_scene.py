"""Route A inspector (also used on every version of a Route B scene).

Read-only: opens the .blend, reports camera, animation, render settings, assets,
textures, lights, passes and missing dependencies, and computes fingerprints so a
revision can prove that approved elements (camera, timing, ...) were preserved.

usage: --cfg shot_config.json --blend scene.blend --out inspect.json
"""
import hashlib
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pv_common as pv  # noqa: E402


def r(x, n=4):
    if isinstance(x, (list, tuple)):
        return [r(v, n) for v in x]
    try:
        return round(float(x), n)
    except Exception:
        return x


def mat_list(m):
    return [r(list(row)) for row in m]


def sha(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


def node_signature(mat):
    if not mat.use_nodes or not mat.node_tree:
        return {"nodes": []}
    sig = []
    for n in sorted(mat.node_tree.nodes, key=lambda n: n.name):
        entry = {"t": n.bl_idname, "n": n.name}
        ins = {}
        for s in n.inputs:
            if hasattr(s, "default_value") and not s.is_linked:
                try:
                    v = s.default_value
                    ins[s.name] = r(list(v)) if hasattr(v, "__len__") else r(v)
                except Exception:
                    pass
        entry["in"] = ins
        sig.append(entry)
    links = sorted(f"{l.from_node.name}.{l.from_socket.name}>{l.to_node.name}.{l.to_socket.name}"
                   for l in mat.node_tree.links)
    return {"nodes": sig, "links": links}


def main():
    ns = pv.parse(lambda p: (p.add_argument("--blend", required=True), p.add_argument("--out", required=True)))
    cfg = pv.load_cfg(ns.cfg)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(ns.blend))
    scene = bpy.context.scene
    vl = bpy.context.view_layer
    f0, f1 = scene.frame_start, scene.frame_end
    rep = {"blender": bpy.app.version_string, "file": os.path.abspath(ns.blend),
           "file_sha256": pv.sha256_file(ns.blend), "problems": [], "warnings": []}

    # ---- render settings
    rd = scene.render
    rep["render"] = {
        "engine": rd.engine, "resolution": [rd.resolution_x, rd.resolution_y, rd.resolution_percentage],
        "fps": rd.fps / rd.fps_base, "frame_range": [f0, f1],
        "samples": scene.cycles.samples if rd.engine == "CYCLES" else None,
        "denoise": scene.cycles.use_denoising if rd.engine == "CYCLES" else None,
        "motion_blur": rd.use_motion_blur, "film_transparent": rd.film_transparent,
        "view_transform": scene.view_settings.view_transform, "display_device": scene.display_settings.display_device,
        "working_space": scene.sequencer_colorspace_settings.name, "units_scale": scene.unit_settings.scale_length,
        "output_format": rd.image_settings.file_format, "output_depth": rd.image_settings.color_depth,
    }
    if rd.engine != "CYCLES":
        rep["warnings"].append(f"render engine is {rd.engine}; pipeline expects CYCLES (will be switched on a versioned copy)")
    if rd.use_motion_blur:
        rep["warnings"].append("motion blur is on; motion-vector pass needs it off (pipeline disables it)")

    # ---- camera + animation
    cam = scene.camera
    if cam is None:
        rep["problems"].append("scene has no active camera")
    else:
        ad = cam.animation_data
        rep["camera"] = {"name": cam.name, "lens_mm": r(cam.data.lens), "sensor_mm": r(cam.data.sensor_width),
                         "sensor_fit": cam.data.sensor_fit, "clip": [r(cam.data.clip_start), r(cam.data.clip_end)],
                         "dof": cam.data.dof.use_dof,
                         "animated": bool(ad and ad.action), "constraints": [c.type for c in cam.constraints]}
        samples = {}
        for f in range(f0, f1 + 1):
            scene.frame_set(f)
            samples[f] = {"m": mat_list(cam.matrix_world), "lens": r(cam.data.lens)}
        scene.frame_set(f0)
        a, b = samples[f0]["m"], samples[f1]["m"]
        rep["camera"]["location_first"] = [a[0][3], a[1][3], a[2][3]]
        rep["camera"]["location_last"] = [b[0][3], b[1][3], b[2][3]]
        camera_fp = sha({"s": samples, "sensor": r(cam.data.sensor_width), "clip": [r(cam.data.clip_start), r(cam.data.clip_end)]})
    # ---- objects, lights, light groups
    objs, lights = [], []
    for o in scene.objects:
        e = {"name": o.name, "type": o.type, "lightgroup": o.lightgroup or None}
        if o.type == "MESH":
            e["verts"] = len(o.data.vertices)
            e["materials"] = [s.material.name if s.material else None for s in o.material_slots]
            for s in o.material_slots:
                if s.material is None:
                    rep["warnings"].append(f"{o.name}: empty material slot")
        if o.type == "LIGHT":
            lights.append({"name": o.name, "kind": o.data.type, "energy": r(o.data.energy),
                           "color": r(list(o.data.color)), "lightgroup": o.lightgroup or None})
        objs.append(e)
    rep["objects"] = objs
    rep["lights"] = lights
    emissive = []
    for o in scene.objects:
        if o.type == "MESH":
            for s in o.material_slots:
                m = s.material
                if m and m.use_nodes and any(n.bl_idname == "ShaderNodeEmission" for n in m.node_tree.nodes):
                    emissive.append({"object": o.name, "material": m.name, "lightgroup": o.lightgroup or None})
    rep["emissive_meshes"] = emissive
    rep["world"] = {"name": scene.world.name if scene.world else None,
                    "lightgroup": (scene.world.lightgroup if scene.world else None) or None}
    rep["view_layer"] = {
        "name": vl.name,
        "lightgroups": [lg.name for lg in vl.lightgroups],
        "aovs": [a.name for a in vl.aovs],
        "passes": {k: bool(getattr(vl, k)) for k in dir(vl) if k.startswith("use_pass_") and isinstance(getattr(vl, k, None), bool)},
        "volume_direct": bool(vl.cycles.use_pass_volume_direct), "volume_indirect": bool(vl.cycles.use_pass_volume_indirect),
        "cryptomatte_depth": vl.pass_cryptomatte_depth,
    }
    for o in lights:
        if o["lightgroup"] and o["lightgroup"] not in rep["view_layer"]["lightgroups"]:
            rep["problems"].append(f"light {o['name']} uses lightgroup '{o['lightgroup']}' not defined on the view layer")
    for nm in ("Combined", "Z", "Normal", "Position", "Vector", "Diffuse"):
        pass

    # ---- assets, textures, missing dependencies
    imgs, missing = [], []
    for im in bpy.data.images:
        if im.source in {"FILE", "SEQUENCE", "MOVIE"} and im.filepath:
            p = bpy.path.abspath(im.filepath)
            ok = os.path.exists(p)
            imgs.append({"name": im.name, "path": p, "exists": ok})
            if not ok:
                missing.append(p)
    libs = []
    for lib in bpy.data.libraries:
        p = bpy.path.abspath(lib.filepath)
        libs.append({"path": p, "exists": os.path.exists(p)})
        if not os.path.exists(p):
            missing.append(p)
    rep["textures"] = imgs
    rep["linked_libraries"] = libs
    rep["missing_dependencies"] = missing
    rep["materials"] = [m.name for m in bpy.data.materials]
    rep["materials_without_principled"] = [
        m.name for m in bpy.data.materials
        if m.use_nodes and m.node_tree and not any(n.bl_idname == "ShaderNodeBsdfPrincipled" for n in m.node_tree.nodes)]
    rep["basecolor_aov_materials"] = [
        m.name for m in bpy.data.materials if m.use_nodes and m.node_tree and
        any(n.bl_idname == "ShaderNodeOutputAOV" and n.aov_name == "BaseColor" for n in m.node_tree.nodes)]
    if missing:
        rep["problems"].append(f"{len(missing)} missing file(s)")
    rep["pv_properties"] = {k: scene[k] for k in scene.keys() if k.startswith("pv_")}

    # ---- fingerprints (approved-element preservation)
    fp = {
        "timing": sha({"fps": r(rd.fps / rd.fps_base), "range": [f0, f1]}),
        "lights": sha([{"n": o.name, "k": o.data.type, "e": r(o.data.energy), "c": r(list(o.data.color)),
                        "m": mat_list(o.matrix_world), "lg": o.lightgroup} for o in scene.objects if o.type == "LIGHT"]
                      + [{"world": scene.world.name if scene.world else None,
                          "nodes": node_signature(type("W", (), {"use_nodes": True, "node_tree": scene.world.node_tree})())
                          if scene.world and scene.world.node_tree else None}]),
        "geometry": sha([{"n": o.name, "m": mat_list(o.matrix_world), "v": len(o.data.vertices),
                          "bb": r([list(c) for c in o.bound_box])} for o in sorted(scene.objects, key=lambda x: x.name) if o.type == "MESH"]),
        "materials": sha({m.name: node_signature(m) for m in bpy.data.materials}),
        "render": sha({"res": [rd.resolution_x, rd.resolution_y], "engine": rd.engine, "fps": r(rd.fps)}),
    }
    if cam is not None:
        fp["camera"] = camera_fp
    rep["fingerprints"] = fp

    os.makedirs(os.path.dirname(os.path.abspath(ns.out)), exist_ok=True)
    with open(ns.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print("[pv] inspect ok:", ns.out, "| problems:", rep["problems"], "| missing:", len(missing))


main()
