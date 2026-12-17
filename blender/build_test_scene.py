"""Route B builder: shot plan -> real Blender 4.5 scene, saved as a versioned .blend.

Test brief: a camera trucks past a foreground pillar, revealing a textured brick
facade with a reflective window. Everything is procedural (no external textures),
so there are no missing dependencies. Objects built here are labelled as such;
nothing is a stand-in for an approved asset.

usage (inside Blender or bpy module):
    --cfg shot_config.json --plan shot_plan.json --out scene/SH010_v001.blend
"""
import json
import math
import os
import sys

import bpy  # noqa: E402  (must precede bmesh/mathutils when bpy is a pip module)
import bmesh  # noqa: E402
from mathutils import Vector  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pv_common as pv  # noqa: E402

LIGHTGROUPS = ["sun", "fill", "world", "sign", "interior_glow"]


def P(plan, path, default):
    cur = plan
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


# --------------------------------------------------------------------------- geometry
def link(obj, coll):
    coll.objects.link(obj)
    return obj


def box(coll, name, size, loc, mat=None, flip=False):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= size[0]
        v.co.y *= size[1]
        v.co.z *= size[2]
    if flip:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    if mat:
        ob.data.materials.append(mat)
    return link(ob, coll)


def cylinder(coll, name, radius, height, loc, mat, segments=96):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                          radius1=radius, radius2=radius, depth=height)
    # Smooth the side wall only: edges between side and cap faces stay sharp, otherwise the
    # long side quads inherit tilted normals from the cap rings (the EXR Normal pass showed it).
    for e in bm.edges:
        fl = e.link_faces
        if len(fl) == 2 and (abs(fl[0].normal.z) > 0.9) != (abs(fl[1].normal.z) > 0.9):
            e.smooth = False
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.data.materials.append(mat)
    return link(ob, coll)


def wall_with_hole(coll, name, width, height, hole, mat, y):
    """Plane in local XY (x across, y up), rotated to face -Y (toward the camera)."""
    x0, x1, y0, y1 = hole
    hw = width / 2.0
    verts = [(-hw, 0, 0), (hw, 0, 0), (hw, height, 0), (-hw, height, 0),
             (x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]
    faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    ob.rotation_euler = (math.radians(90), 0, 0)
    ob.location = (0, y, 0)
    ob.data.materials.append(mat)
    return link(ob, coll)


def ground(coll, name, size, mat):
    me = bpy.data.meshes.new(name)
    s = size / 2.0
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    me.update()
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(mat)
    return link(ob, coll)


# --------------------------------------------------------------------------- materials
def new_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    return m, nt


def principled_mat(name, base=(0.5, 0.5, 0.5, 1), rough=0.5, metallic=0.0, spec=0.5):
    m, nt = new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    pr = nt.nodes.new("ShaderNodeBsdfPrincipled")
    pr.location = (300, 0)
    pr.inputs["Base Color"].default_value = base
    pr.inputs["Roughness"].default_value = rough
    pr.inputs["Metallic"].default_value = metallic
    nt.links.new(pr.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, pr


def mat_brick():
    m, nt, pr = principled_mat("Mat_Brick", rough=0.8)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-900, 0)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.location = (-700, 0)
    mp.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.location = (-480, 100)
    br.offset = 0.5
    br.offset_frequency = 2
    br.squash = 1.0
    br.inputs["Color1"].default_value = (0.42, 0.14, 0.09, 1)
    br.inputs["Color2"].default_value = (0.27, 0.09, 0.06, 1)
    br.inputs["Mortar"].default_value = (0.55, 0.53, 0.5, 1)
    br.inputs["Scale"].default_value = 4.0
    br.inputs["Mortar Size"].default_value = 0.018
    br.inputs["Bias"].default_value = 0.0
    br.inputs["Brick Width"].default_value = 0.5
    br.inputs["Row Height"].default_value = 0.25
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.location = (-480, -250)
    nz.inputs["Scale"].default_value = 18.0
    nz.inputs["Detail"].default_value = 8.0
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.location = (-200, 80)
    mix.inputs["Factor"].default_value = 0.55
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (60, -250)
    bump.inputs["Strength"].default_value = 0.8
    bump.inputs["Distance"].default_value = 0.02
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], br.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], nz.inputs["Vector"])
    nt.links.new(br.outputs["Color"], mix.inputs["A"])
    nt.links.new(nz.outputs["Fac"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], pr.inputs["Base Color"])
    nt.links.new(br.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], pr.inputs["Normal"])
    return m


def mat_concrete(name, tint=(0.52, 0.51, 0.49, 1)):
    m, nt, pr = principled_mat(name, base=tint, rough=0.78)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-800, 0)
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.location = (-560, 0)
    nz.inputs["Scale"].default_value = 6.0
    nz.inputs["Detail"].default_value = 12.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-300, 100)
    ramp.color_ramp.elements[0].color = (tint[0] * 0.55, tint[1] * 0.55, tint[2] * 0.55, 1)
    ramp.color_ramp.elements[1].color = (min(tint[0] * 1.15, 1), min(tint[1] * 1.15, 1), min(tint[2] * 1.15, 1), 1)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-60, -250)
    bump.inputs["Strength"].default_value = 0.5
    bump.inputs["Distance"].default_value = 0.01
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], pr.inputs["Base Color"])
    nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], pr.inputs["Normal"])
    return m


def mat_glass():
    m, nt = new_mat("Mat_Glass")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    g = nt.nodes.new("ShaderNodeBsdfGlass")
    g.location = (0, 0)
    g.inputs["Color"].default_value = (0.92, 0.97, 0.98, 1)
    g.inputs["Roughness"].default_value = 0.02
    g.inputs["IOR"].default_value = 1.45
    nt.links.new(g.outputs["BSDF"], out.inputs["Surface"])
    return m


def mat_emission(name, color, strength):
    m, nt = new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def build_world(scene, sun_elev_deg, strength):
    w = bpy.data.worlds.new("World_Sky")
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    sky = nt.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "NISHITA"
    sky.sun_disc = False  # direct sun comes from the SUN light so it gets its own light group
    sky.sun_elevation = math.radians(sun_elev_deg)
    sky.sun_rotation = math.radians(210)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = strength
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    scene.world = w
    w.lightgroup = "world"


# --------------------------------------------------------------------------- main
def main():
    ns = pv.parse(lambda p: (p.add_argument("--plan", required=True), p.add_argument("--out", required=True)))
    cfg = pv.load_cfg(ns.cfg)
    plan = json.load(open(ns.plan, "r", encoding="utf-8"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = cfg["shot"]
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    coll = bpy.data.collections.new("SH_BUILD")
    scene.collection.children.link(coll)

    # ---- layout from plan (defaults = the approved test brief)
    facade_y = P(plan, "layout.facade_y", 10.0)
    wall_w, wall_h = P(plan, "layout.wall_w", 16.0), P(plan, "layout.wall_h", 9.0)
    win_x, win_w = P(plan, "layout.window.x", 3.0), P(plan, "layout.window.w", 2.4)
    win_z0, win_h = P(plan, "layout.window.z0", 1.0), P(plan, "layout.window.h", 2.2)
    pil = P(plan, "layout.pillar.pos", [-0.8, 0.0, 0.0])
    pil_r, pil_h = P(plan, "layout.pillar.r", 0.45), P(plan, "layout.pillar.h", 6.0)

    m_brick, m_conc, m_pb = mat_brick(), mat_concrete("Mat_Concrete"), mat_concrete("Mat_Concrete_B", (0.45, 0.46, 0.47, 1))
    m_ground = mat_concrete("Mat_Ground", (0.30, 0.30, 0.31, 1))
    m_glass = mat_glass()
    m_frame, _, _ = principled_mat("Mat_MetalFrame", base=(0.035, 0.037, 0.04, 1), rough=0.35, metallic=1.0)
    m_room, _, _ = principled_mat("Mat_InteriorWall", base=(0.78, 0.66, 0.52, 1), rough=0.9)
    m_glow = mat_emission("Mat_InteriorGlow", (1.0, 0.72, 0.42, 1), 9.0)
    m_neon = mat_emission("Mat_SignNeon", (0.1, 0.9, 1.0, 1), 7.0)
    m_bill = mat_emission("Mat_Billboard", (1.0, 0.45, 0.1, 1), 10.0)

    ground(coll, "Ground", 90.0, m_ground)
    hx0, hx1 = win_x - win_w / 2, win_x + win_w / 2
    hy0, hy1 = win_z0, win_z0 + win_h
    wall_with_hole(coll, "Facade", wall_w, wall_h, (hx0, hx1, hy0, hy1), m_brick, facade_y)
    cz = (hy0 + hy1) / 2
    box(coll, "Window_Glass", (win_w, 0.03, win_h), (win_x, facade_y + 0.12, cz), m_glass)
    t = 0.12
    box(coll, "Window_Frame_L", (t, 0.16, win_h + 2 * t), (hx0 - t / 2 + 0.02, facade_y - 0.04, cz), m_frame)
    box(coll, "Window_Frame_R", (t, 0.16, win_h + 2 * t), (hx1 + t / 2 - 0.02, facade_y - 0.04, cz), m_frame)
    box(coll, "Window_Frame_B", (win_w, 0.16, t), (win_x, facade_y - 0.04, hy0 - t / 2 + 0.02), m_frame)
    box(coll, "Window_Frame_T", (win_w, 0.16, t), (win_x, facade_y - 0.04, hy1 + t / 2 - 0.02), m_frame)
    room = box(coll, "Interior_Room", (win_w + 1.4, 3.0, win_h + 0.6), (win_x, facade_y + 1.7, cz), m_room, flip=True)
    box(coll, "Interior_Light", (1.8, 1.4, 0.04), (win_x, facade_y + 1.7, cz + (win_h + 0.6) / 2 - 0.05), m_glow)
    box(coll, "Sign_Neon", (win_w, 0.08, 0.22), (win_x, facade_y - 0.1, hy1 + 0.55), m_neon)
    cylinder(coll, "Pillar", pil_r, pil_h, (pil[0], pil[1], pil[2] + pil_h / 2), m_conc)
    cylinder(coll, "Pillar_B", pil_r * 0.7, pil_h * 0.8, (4.6, 3.2, pil_h * 0.4), m_pb)
    box(coll, "Billboard_Reflect", (14.0, 0.15, 6.0), (8.0, -16.0, 3.5), m_bill)

    # ---- lights (each gets a named light group)
    sun_dir = Vector(P(plan, "lighting.sun.dir", [0.45, 0.75, -0.48])).normalized()
    sun_d = bpy.data.lights.new("SUN", "SUN")
    sun_d.energy = P(plan, "lighting.sun.energy", 1.6)
    sun_d.color = P(plan, "lighting.sun.color", [1.0, 0.82, 0.62])
    sun_d.angle = math.radians(0.6)
    sun = link(bpy.data.objects.new("SUN", sun_d), coll)
    sun.rotation_euler = sun_dir.to_track_quat("-Z", "Y").to_euler()
    pv.assign_lightgroup(sun, "sun")

    fill_d = bpy.data.lights.new("FILL", "AREA")
    fill_d.shape = "DISK"
    fill_d.size = 6.0
    fill_d.energy = P(plan, "lighting.fill.energy", 450.0)
    fill_d.color = (0.65, 0.78, 1.0)
    fill = link(bpy.data.objects.new("FILL", fill_d), coll)
    fill.location = (-5.0, -7.0, 6.0)
    fill.rotation_euler = (Vector((0.5, 8.0, -4.5)).normalized()).to_track_quat("-Z", "Y").to_euler()
    pv.assign_lightgroup(fill, "fill")

    for nm, lg in (("Sign_Neon", "sign"), ("Billboard_Reflect", "sign"), ("Interior_Light", "interior_glow")):
        pv.assign_lightgroup(bpy.data.objects[nm], lg)

    build_world(scene, P(plan, "lighting.sky_elevation_deg", 11.0), P(plan, "lighting.sky_strength", 0.5))

    # ---- camera: linear truck, tracked to a fixed target
    cs = P(plan, "camera.start", [-3.5, -6.0, 1.7])
    ce = P(plan, "camera.end", [3.5, -6.0, 1.7])
    tgt = P(plan, "camera.target", [0.0, facade_y, 2.2])
    target = link(bpy.data.objects.new("SH_CAM_TARGET", None), coll)
    target.location = tgt
    target.empty_display_type = "PLAIN_AXES"
    cam_d = bpy.data.cameras.new(cfg["shot"] + "_CAM")
    cam_d.lens = P(plan, "camera.lens_mm", 35.0)
    cam_d.sensor_width = P(plan, "camera.sensor_mm", 36.0)
    cam_d.sensor_fit = "HORIZONTAL"
    cam_d.clip_start, cam_d.clip_end = 0.1, 250.0
    cam_d.dof.use_dof = False
    cam = link(bpy.data.objects.new(cfg["shot"] + "_CAM", cam_d), coll)
    con = cam.constraints.new("TRACK_TO")
    con.target = target
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    scene.camera = cam

    try:
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    except Exception:
        pass
    f0, f1 = int(cfg["frame_start"]), int(cfg["frame_end"])
    cam.location = cs
    cam.keyframe_insert("location", frame=f0)
    cam.location = ce
    cam.keyframe_insert("location", frame=f1)

    # ---- shot settings + pipeline passes
    pv.apply_render_settings(scene, cfg, "exr")
    pv.set_view_transform(scene, "AgX")
    scene.render.image_settings.file_format = "OPEN_EXR_MULTILAYER"
    scene.render.image_settings.color_depth = str(cfg.get("exr_depth", "32"))
    scene.render.image_settings.exr_codec = cfg.get("exr_codec", "ZIP")
    vl = bpy.context.view_layer
    vl.name = "ViewLayer"
    pv.enable_passes(scene, vl, LIGHTGROUPS, have_volume=False)
    patched, skipped = pv.inject_basecolor_aov()

    scene["pv_shot"] = cfg["shot"]
    scene["pv_version"] = cfg["version"]
    scene["pv_route"] = "B"
    scene["pv_built_with"] = "PixelVerse build_test_scene.py (procedural, no external assets)"
    scene["pv_basecolor_aov_materials"] = ",".join(patched)

    os.makedirs(os.path.dirname(os.path.abspath(ns.out)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(ns.out), compress=True)
    print("[pv] saved", ns.out, "| base-colour AOV on:", patched, "| skipped:", skipped)


main()
