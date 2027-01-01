# Hunter-eye pictures of art/enclosures.glb (with art/terrain.glb when it exists), lit only by the baked colours like on the PSP.
#   venv/bin/python enclosures_preview.py --ranch /root/mhf60/ranch [view ...]
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import json
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ranch_mesh import PLAIN  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--ranch", default="/root/mhf60/ranch")
ap.add_argument("--no-terrain", action="store_true")
ap.add_argument("--prefix", default="enclos-")
ap.add_argument("views", nargs="*")
a = ap.parse_args()
lay = json.load(open(a.ranch + "/layout.json"))
pens = {p["id"]: p for p in lay["enclosures"]}
bpy.ops.wm.read_factory_settings(use_empty=True)
terrain = a.ranch + "/art/terrain.glb"
has = os.path.exists(terrain) and not a.no_terrain
if has:
    bpy.ops.import_scene.gltf(filepath=terrain)
bpy.ops.import_scene.gltf(filepath=a.ranch + "/art/enclosures.glb")
for ob in list(bpy.data.objects):
    if ob.name.startswith("col_"):
        bpy.data.objects.remove(ob)


def flat(mt):
    """Texture times baked colour, no light; back faces culled, cutouts tested at one half."""
    name = mt.name.split(".")[0].removeprefix("tex_")
    path = f"{a.ranch}/art/textures/{name}.png"
    mt.use_nodes = True
    nt = mt.node_tree
    nt.nodes.clear()
    new, link = nt.nodes.new, nt.links.new
    vc = new("ShaderNodeVertexColor")
    vc.layer_name = "Color"
    mul = new("ShaderNodeMix")
    mul.data_type, mul.blend_type = "RGBA", "MULTIPLY"
    mul.inputs[0].default_value = 1
    link(vc.outputs[0], mul.inputs[6])
    em, out, tr, mix = new("ShaderNodeEmission"), new("ShaderNodeOutputMaterial"), new("ShaderNodeBsdfTransparent"), new("ShaderNodeMixShader")
    geo, both = new("ShaderNodeNewGeometry"), new("ShaderNodeMath")
    both.operation, both.use_clamp = "SUBTRACT", True
    both.inputs[0].default_value = 1
    if os.path.exists(path):
        t = new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(path, check_existing=True)
        t.image.colorspace_settings.name = "Non-Color"
        link(t.outputs[0], mul.inputs[7])
        if name.endswith("_a"):
            th = new("ShaderNodeMath")
            th.operation = "GREATER_THAN"
            th.inputs[1].default_value = 0.5
            link(t.outputs[1], th.inputs[0])
            link(th.outputs[0], both.inputs[0])
    else:
        mul.inputs[7].default_value = (*PLAIN.get(name, (0.5, 0.5, 0.5)), 1)
        if name.endswith("_a"):
            both.inputs[0].default_value = 0.3
    if name.endswith("_t"):
        both.inputs[0].default_value = 0.7
    link(geo.outputs["Backfacing"], both.inputs[1])
    link(mul.outputs[2], em.inputs[0])
    link(both.outputs[0], mix.inputs[0])
    link(tr.outputs[0], mix.inputs[1])
    link(em.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])


for mt in bpy.data.materials:
    flat(mt)
for ob in bpy.data.objects:
    if ob.type == "MESH" and ob.data.color_attributes:
        ob.data.color_attributes[0].name = "Color"


def solid(name, col):
    mt = bpy.data.materials.new(name)
    mt.use_nodes = True
    nt = mt.node_tree
    nt.nodes.clear()
    e, o = nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeOutputMaterial")
    e.inputs[0].default_value = (*col, 1)
    nt.links.new(e.outputs[0], o.inputs[0])
    return mt


if not has:
    bpy.ops.mesh.primitive_plane_add(size=12000, location=(10000, -10000, -0.5))
    bpy.context.object.data.materials.append(solid("ground", (0.42, 0.50, 0.30)))


def hunter(x, z):
    """A plain 170-unit figure for scale."""
    for h, r, y, c in ((120, 24, 60, (0.55, 0.2, 0.18)), (50, 16, 145, (0.8, 0.62, 0.5))):
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=r, depth=h, location=(x, -z, y))
        bpy.context.object.data.materials.append(solid("h", c))


sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.samples = 12
sc.cycles.use_denoising = False
sc.cycles.transparent_max_bounces = 32
sc.view_settings.view_transform = "Raw"
sc.render.resolution_x, sc.render.resolution_y = 960, 544
sc.render.threads_mode, sc.render.threads = "FIXED", 6
sc.world = bpy.data.worlds.new("w")
sc.world.use_nodes = True
sc.world.node_tree.nodes["Background"].inputs[0].default_value = (0.62, 0.74, 0.86, 1)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
sc.camera = cam
cam.data.clip_start, cam.data.clip_end = 5, 30000


def shot(name, eye, look, fov):
    cam.location = (eye[0], -eye[2], eye[1])
    d = Vector((look[0], -look[2], look[1])) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "VERTICAL" if fov == TOWN else "AUTO"
    cam.data.angle = math.radians(fov)
    sc.render.filepath = f"{a.ranch}/out/{a.prefix}{name}.png"
    bpy.ops.render.render(write_still=True)


TOWN = 56.9
views = {}
for k, p in pens.items():
    gx, _, gz = p["gate"]
    cx, _, cz = p["center"]
    n = math.hypot(gx - cx, gz - cz)
    ux, uz = (gx - cx) / n, (gz - cz) / n
    hx, hz = gx + ux * 210 - uz * 120, gz + uz * 210 + ux * 120
    hunter(hx, hz)
    # the town camera as measured in the game: 306 high, 624 behind the hunter, looking 185 above the ground
    views[k] = ((hx + ux * 615 + uz * 105, 306, hz + uz * 615 - ux * 105), (hx, 185, hz), TOWN)
    far = 0.75 if k == "aviary" else 1
    views[k + "-dessus"] = ((cx + ux * 1500 * far + 300, 1150 * far, cz + uz * 1500 * far + 500), (cx, 20 if far == 1 else 250, cz), 50)
views["arche"] = ((9960, 306, 13700), (10000, 185, 13070), TOWN)
views["place"] = ((10180, 306, 11670), (10060, 185, 11050), TOWN)
views["place-est"] = ((9960, 260, 10900), (10560, 60, 10580), 66)
views["place-ouest"] = ((10120, 260, 10820), (9480, 60, 10500), 66)
import pen_outlines  # noqa: E402
qx, qz = pen_outlines.outline(pens["terraces"])[2]
views["terraces-coin"] = ((qx + 420, 560, qz + 420), (qx, 200, qz), 50)
views["ponton"] = ((8100, 230, 9640), (7950, 20, 8900), 55)
views["ensemble"] = ((10000, 3600, 14600), (10000, 0, 9650), 52)
hunter(10060, 11050)
hunter(10000, 13070)
for n in a.views or views:
    shot(n, *views[n])
