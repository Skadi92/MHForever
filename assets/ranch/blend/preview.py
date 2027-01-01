# Preview of art/*.glb the way the PSP draws it: texture x vertex colour, no lights, screen-space values, distance fog, the town camera.
#   venv/bin/python assets/ranch/blend/preview.py <textures folder> <out prefix> <views or "all"> file.glb [more.glb]
# SPDX-License-Identifier: GPL-3.0-or-later
import math
import os
import sys

import bpy
from mathutils import Vector

TEX, PREFIX, WANT = sys.argv[1:4]
bpy.ops.wm.read_factory_settings(use_empty=True)
for f in sys.argv[4:]:
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(f))
sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.samples = 12
sc.cycles.transparent_max_bounces = 24
sc.cycles.max_bounces = 0
sc.cycles.use_denoising = False
sc.render.threads_mode = "FIXED"
sc.render.threads = 8
sc.view_settings.view_transform = "Raw"
sc.display_settings.display_device = "sRGB"
sc.render.resolution_x, sc.render.resolution_y = 960, 544
FOG = (0.72, 0.80, 0.90)
cache = {}


def mat(name, blend, sky):
    key = (name, blend, sky)
    if key in cache:
        return cache[key]
    m = bpy.data.materials.new("v")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N, K = nt.nodes.new, nt.links.new
    path = f"{TEX}/{name}.png"
    if os.path.exists(path):
        t = N("ShaderNodeTexImage")
        t.image = bpy.data.images.load(path, check_existing=True)
        t.image.colorspace_settings.name = "Non-Color"
        t.image.alpha_mode = "CHANNEL_PACKED"
        t.interpolation = "Linear"
        rgb, al = t.outputs[0], t.outputs[1]
    else:
        t = N("ShaderNodeRGB")
        t.outputs[0].default_value = (0.5, 0.45, 0.4, 1)
        rgb, al = t.outputs[0], None
    c = N("ShaderNodeVertexColor")
    c.layer_name = "Color"
    x = N("ShaderNodeMix")
    x.data_type, x.blend_type = "RGBA", "MULTIPLY"
    x.inputs[0].default_value = 1
    K(rgb, x.inputs[6])
    K(c.outputs[0], x.inputs[7])
    last = x.outputs[2]
    if not sky:
        cam = N("ShaderNodeCameraData")
        mr = N("ShaderNodeMapRange")
        mr.inputs[1].default_value, mr.inputs[2].default_value, mr.inputs[4].default_value = 2500, 16000, 0.75
        K(cam.outputs[2], mr.inputs[0])
        f = N("ShaderNodeMix")
        f.data_type = "RGBA"
        f.inputs[7].default_value = (*FOG, 1)
        K(mr.outputs[0], f.inputs[0])
        K(last, f.inputs[6])
        last = f.outputs[2]
    e = N("ShaderNodeEmission")
    K(last, e.inputs[0])
    sh = e.outputs[0]
    out = N("ShaderNodeOutputMaterial")
    alpha = None
    if blend:
        a = N("ShaderNodeMath")
        a.operation = "MULTIPLY"
        a.inputs[0].default_value = 1
        if al and name.endswith(("_t", "_a")):
            K(al, a.inputs[0])
        K(c.outputs[1], a.inputs[1])
        alpha = a.outputs[0]
    elif name.endswith("_a") and al:
        a = N("ShaderNodeMath")
        a.operation = "GREATER_THAN"
        a.inputs[1].default_value = 0.5
        K(al, a.inputs[0])
        alpha = a.outputs[0]
    if name.endswith("_a") is False:  # one-sided faces vanish from behind, as on the console
        geo = N("ShaderNodeNewGeometry")
        s = N("ShaderNodeMath")
        s.operation = "SUBTRACT"
        s.inputs[0].default_value = 1
        K(geo.outputs["Backfacing"], s.inputs[1])
        if alpha:
            q = N("ShaderNodeMath")
            q.operation = "MULTIPLY"
            K(alpha, q.inputs[0])
            K(s.outputs[0], q.inputs[1])
            alpha = q.outputs[0]
        else:
            alpha = s.outputs[0]
    if alpha:
        tr = N("ShaderNodeBsdfTransparent")
        mx = N("ShaderNodeMixShader")
        K(alpha, mx.inputs[0])
        K(tr.outputs[0], mx.inputs[1])
        K(sh, mx.inputs[2])
        sh = mx.outputs[0]
    K(sh, out.inputs[0])
    cache[key] = m
    return m


for ob in list(sc.objects):
    if ob.type != "MESH":
        continue
    if ob.name.startswith("col_"):
        ob.hide_render = True
        continue
    blend = ob.name.startswith("water_")
    for s in ob.material_slots:
        n = s.material.name.split(".")[0]
        s.material = mat(n[4:] if n.startswith("tex_") else n, blend, ob.name.startswith("sky_"))
    if ob.name.startswith("water_a"):  # ray tracing cannot draw two equal faces in order, so lift each painted layer a hair
        me = ob.data
        order = ["grass", "grass_dirt", "path", "mud", "sand", "straw", "rock", "snow"]
        names = {id(m): k[0] for k, m in cache.items()}
        co = [v.co.copy() for v in me.vertices]
        vs, fs, uv, col, mi = [], [], [], [], []
        ul, cl = me.uv_layers[0].data, me.color_attributes[0].data
        corner = me.color_attributes[0].domain == "CORNER"
        for p in me.polygons:
            lift = 0.06 * order.index(names[id(me.materials[p.material_index])].removesuffix("_edge_t"))
            fs.append([len(vs) + i for i in range(3)])
            for li in p.loop_indices:
                v = me.loops[li].vertex_index
                vs.append(co[v] + Vector((0, 0, lift)))
                uv.append(tuple(ul[li].uv))
                col.append(tuple(cl[li if corner else v].color))
            mi.append(p.material_index)
        nm = bpy.data.meshes.new("fade")
        nm.from_pydata(vs, [], fs)
        for m in me.materials:
            nm.materials.append(m)
        l2 = nm.uv_layers.new(name="UVMap")
        c2 = nm.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
        for i in range(len(vs)):
            l2.data[i].uv = uv[i]
            c2.data[i].color = col[i]
        for p, k in zip(nm.polygons, mi):
            p.material_index = k
        ob.data = nm
    elif blend:
        ob.location.z += 2.5


def box(c, s, col):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(c[0], -c[2], c[1]), scale=(s[0], s[2], s[1]))
    m = bpy.data.materials.new("d")
    m.use_nodes = True
    m.node_tree.nodes.clear()
    e = m.node_tree.nodes.new("ShaderNodeEmission")
    e.inputs[0].default_value = (*col, 1)
    o = m.node_tree.nodes.new("ShaderNodeOutputMaterial")
    m.node_tree.links.new(e.outputs[0], o.inputs[0])
    bpy.context.object.data.materials.append(m)
    return bpy.context.object


dummy = [(box((0, 0, 0), (46, 78, 34), (.34, .24, .2)), 39), (box((0, 0, 0), (62, 62, 38), (.62, .2, .16)), 109), (box((0, 0, 0), (28, 30, 28), (.8, .62, .5)), 155)]
cd = bpy.data.cameras.new("c")
cam = bpy.data.objects.new("c", cd)
sc.collection.objects.link(cam)
sc.camera = cam
cd.sensor_fit = "VERTICAL"
cd.angle = 0.9935
cd.clip_start, cd.clip_end = 10, 80000
# name: hunter x, z, heading in degrees (0 = looking to -z, 90 = looking to +x)
VIEWS = {"entree": (10000, 12650, 0), "place": (10000, 11150, 0), "mare": (8900, 8950, -60), "terrasses": (11150, 8950, 62), "long": (10000, 8750, 0), "rond": (9000, 11250, -75),
         "hexa": (11050, 11200, 75), "retour": (10000, 10200, 180), "ruisseau": (7500, 9150, -25), "haut": (12350, 8600, -100), "sud": (9300, 11900, 135)}
deps = bpy.context.evaluated_depsgraph_get()
for name, v in VIEWS.items():
    if WANT != "all" and name not in WANT.split(","):
        continue
    x, z, h = v
    y = 0
    for ob in sc.objects:
        if ob.name.startswith("col_floor"):
            hit, loc, *_ = ob.ray_cast(Vector((x, -z, 2000)), Vector((0, 0, -1)))
            y = loc.z if hit else 0
    for ob, k in dummy:
        ob.location = (x, -z, y + k)
        ob.rotation_euler[2] = -math.radians(h)
    a = math.radians(h)
    f = Vector((math.sin(a), math.cos(a), 0))
    eye = Vector((x, -z, y + 306)) - f * 624
    for ob in sc.objects:
        if ob.name.startswith("col_floor"):
            hit, loc, *_ = ob.ray_cast(Vector((eye.x, eye.y, 2000)), Vector((0, 0, -1)))
            if hit:
                eye.z = max(eye.z, loc.z + 80)
    cam.location = eye
    cam.rotation_euler = (Vector((x, -z, y + 185)) - eye).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = os.path.abspath(f"{PREFIX}{name}.png")
    bpy.ops.render.render(write_still=True)
if WANT == "all" or "ensemble" in WANT:
    for ob, k in dummy:
        ob.location = (10000, -11400, k)
    cam.location = (10000, -15900, 6200)
    cam.rotation_euler = (Vector((10000, -9700, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cd.angle = 0.85
    sc.render.filepath = os.path.abspath(f"{PREFIX}ensemble.png")
    bpy.ops.render.render(write_still=True)
if WANT == "all" or "plan" in WANT:
    cd.type, cd.ortho_scale = "ORTHO", 8600
    sc.render.resolution_x = sc.render.resolution_y = 1100
    cam.location, cam.rotation_euler = (10000, -10300, 9000), (0, 0, 0)
    sc.render.filepath = os.path.abspath(f"{PREFIX}plan.png")
    bpy.ops.render.render(write_still=True)
