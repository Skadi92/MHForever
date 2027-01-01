# The ranch's six pens, their gates and signs, and the plaza's buildings and props, as one glTF file.
#   venv/bin/python enclosures.py --ranch /root/mhf60/ranch [--out art/enclosures.glb]
# Positions come from layout.json, heights from art/terrain.glb (col_floor_*) when it exists. glTF axes = game axes.
# The pens are in ranch_pens.py, the entrance and the plaza in ranch_plaza.py, the primitives in ranch_mesh.py.
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ranch_mesh as rm  # noqa: E402
import ranch_pictos as pictos  # noqa: E402
from pen_outlines import outline  # noqa: E402
from ranch_base import Ground  # noqa: E402
from ranch_pens import Pens  # noqa: E402
from ranch_plaza import Plaza  # noqa: E402

# stand-ins painted from a shared texture with a tint, so that no extra picture is needed
ALIAS = {"lamp": ("snow", (0.80, 0.71, 0.53)), "sack": ("rope", (0.95, 0.9, 0.8)), "paper": ("snow", (1.35, 1.2, 0.88)),
         "antler": ("snow", (0.95, 0.86, 0.68)), "gold": ("iron", (2.2, 1.7, 0.7))}


class Ranch(Pens, Plaza):
    pass


def gaps(solids, pens):
    """Lists distances between solids that a hunter could squeeze into without being able to turn round."""
    from shapely.geometry import LineString, Polygon
    shapes = {f"{n}#{k}": Polygon([(p[0], p[2]) for p in pts]) for k, (n, pts) in enumerate(solids)}
    for p in pens.values():
        q = [(a[0], a[2]) for a in p.line]
        shapes["fence_" + p.id] = LineString(q + q[:1])
    names = list(shapes)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d = shapes[a].distance(shapes[b])
            if d < 130:
                print(f"  narrow: {a} - {b}: {d:.0f}")


def contours(ranch, path):
    """For whoever puts animals in the pens: added to the outlines of pen_outlines.py under "_animals"."""
    from shapely.geometry import Point, Polygon
    flat = lambda pts: [[round(float(p[0]), 1), round(float(p[2]), 1)] for p in pts]
    data = {p["id"]: flat([np.array([x, 0, z]) for x, z in outline(p)]) for p in ranch.layout["enclosures"]}
    half = {"round": 20, "hex": 32, "pond": 22, "terraces": 26, "long": 32, "aviary": 24}  # of the fence
    data["_animals"] = {"note": "x, z in game units. inner: face of the fence an animal must not cross; gate: its two posts and its middle; obstacles: solid outlines inside"}
    for key, pen in ranch.pens.items():
        poly = Polygon([(p[0], p[2]) for p in pen.line]).buffer(-half[key], join_style="mitre").simplify(4)
        inside = [{"name": n, "outline": flat(pts)} for n, pts in ranch.solids if poly.intersects(Polygon([(p[0], p[2]) for p in pts]))]
        if key == "pond":
            inside.append({"name": "jetty stands outside the fence; water over 35 deep starts 120 inside the fence, the hunter's side keeps out by col_wall_pond_deep"})
        data["_animals"][key] = {"inner": [[round(x, 1), round(z, 1)] for x, z in list(poly.exterior.coords)[:-1]], "ground_y_center": round(float(ranch.g(pen.c[0], pen.c[2])), 1),
                                 "gate": {"posts": flat([pen.a, pen.b]), "middle": flat([pen.gate])[0], "outward": [round(float(pen.w[0]), 3), round(float(pen.w[2]), 3)]}, "obstacles": inside}
    json.dump(data, open(path, "w"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ranch", default="/root/mhf60/ranch")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = a.out or os.path.join(a.ranch, "art/enclosures.glb")
    tex = os.path.join(a.ranch, "art/textures")
    os.makedirs(tex, exist_ok=True)
    pictos.draw(os.path.join(tex, "picto.png"))
    pictos.driftwood(os.path.join(tex, "driftwood.png"))
    layout = json.load(open(os.path.join(a.ranch, "layout.json")))
    ground = Ground(os.path.join(a.ranch, "art/terrain.glb"))
    print("terrain floor:", "yes" if ground.tree else "no, y=0 everywhere")
    ranch = Ranch(layout, ground)
    ranch.build_pens()
    ranch.build_plaza()
    ranch.lay_snow()
    ranch.shades()
    for m in ranch.meshes:
        for f in m.faces:
            if f["mat"] in ALIAS:
                f["mat"], t = ALIAS[f["mat"]]
                f["tint"] = f["tint"] * np.array(t)
            uv = np.array(f["uv"])
            span, mid = np.ptp(uv, axis=0), (uv.max(0) + uv.min(0)) / 2
            assert (span <= 3.8).all(), (m.name, f["mat"], span)
            shift = []
            for q, centre in enumerate((0.0, 1.0)):  # glTF v = 1 - v: both stay within +-1.9 in the file
                s = -round(mid[q] - 0.5)
                if abs(mid[q] + s - centre) + span[q] / 2 > 1.9:
                    s = centre - mid[q]
                shift.append(s)
            f["uv"] = [(u + shift[0], v + shift[1]) for u, v in f["uv"]]
    shade = [m for m in ranch.meshes if m.name.startswith("water_")]
    rm.bake([m for m in ranch.meshes if m not in shade], ground)
    for m in shade:
        for f in m.faces:
            f["c"] = [(*f["tint"], a) for a in f["alpha"]]
    rm.to_blender(ranch.meshes, ranch.walls, lambda n: os.path.exists(os.path.join(tex, n + ".png")))
    rm.export(out)
    contours(ranch, os.path.join(a.ranch, "notes/enclos-contours.json"))
    groups = {}
    for m in ranch.meshes:
        parts = m.name.split("_")
        key = parts[2] if parts[1] in ("pen", "gate") else "shade" if parts[0] == "water" else "plaza+entrance"
        groups[key] = groups.get(key, 0) + m.tris()
        print(f"  {m.name:30s} {m.tris():5d} triangles, materials: {', '.join(sorted({f['mat'] for f in m.faces}))}")
    print("triangles per pen:", groups, "total", sum(groups.values()))
    print("collision quads:", sum(len(q) for q in ranch.walls.values()))
    gaps(ranch.solids, ranch.pens)


if __name__ == "__main__":
    main()
