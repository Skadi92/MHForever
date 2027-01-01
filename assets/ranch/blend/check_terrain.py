# Checks on art/terrain.glb: budget, coordinates, closed floor, flat pens, and a walk from the entrance to every gate.
#   venv/bin/python assets/ranch/blend/check_terrain.py <layout.json> <pen outlines json> <terrain.glb>
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import struct
import sys
from collections import Counter, deque

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

layout, pens = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
b = open(sys.argv[3], "rb").read()
n = struct.unpack_from("<I", b, 12)[0]
g, blob = json.loads(b[20:20 + n]), b[28 + n:]
TY = {5126: "<f4", 5123: "<u2", 5125: "<u4", 5121: "u1"}


def acc(i):
    a = g["accessors"][i]
    v = g["bufferViews"][a["bufferView"]]
    k = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    d = np.frombuffer(blob, TY[a["componentType"]], a["count"] * k, v.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, k)
    return d / np.iinfo(d.dtype).max if a.get("normalized") else d


vis = verts = 0
tri = {}
for nd in g["nodes"]:
    assert not {"translation", "rotation", "scale", "matrix"} & set(nd), nd
    for p in g["meshes"][nd["mesh"]]["primitives"]:
        at = p["attributes"]
        pos, ix = acc(at["POSITION"]).astype(float), acc(p["indices"]).ravel()
        tri.setdefault(nd["name"], []).append(pos[ix].reshape(-1, 3, 3))
        t = pos[ix].reshape(-1, 3, 3)
        assert (np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) > 0.5).all(), ("flat triangle", nd["name"])
        if not nd["name"].startswith("col_"):
            vis, verts = vis + len(ix) // 3, verts + len(pos)
            c, uv = acc(at["COLOR_0"]), acc(at["TEXCOORD_0"])
            assert c.shape[1] == 4 and abs(uv).max() <= 1.9, (nd["name"], c.shape, abs(uv).max())
            if nd["name"].startswith(("static_", "sky_")):
                assert c[:, 3].min() > 0.99, nd["name"]
tri = {k: np.concatenate(v) for k, v in tri.items()}
print("visible triangles", vis, "vertices", verts)
assert vis <= 5000
F = np.concatenate([v for k, v in tri.items() if k.startswith("col_floor")])
nr = np.cross(F[:, 1] - F[:, 0], F[:, 2] - F[:, 0])
print("floor triangles", len(F), "steepest normal y", round(float((nr[:, 1] / np.linalg.norm(nr, axis=1)).min()), 2))
assert (nr[:, 1] > 0).all()
edge = Counter(tuple(sorted((tuple(t[i].round(1)), tuple(t[(i + 1) % 3].round(1))))) for t in F for i in range(3))
rim = [e for e, c in edge.items() if c == 1]
deg = Counter(p for e in rim for p in e)
assert max(edge.values()) == 2 and set(deg.values()) == {2}
chain, cur = 1, rim[0][1]
left = set(rim[1:])
while (nx := next((e for e in left if cur in e), None)):
    left.remove(nx)
    cur = nx[0] if nx[1] == cur else nx[1]
    chain += 1
print("floor rim: one closed loop of", chain, "edges, left over", len(left))
assert not left
polys = [Polygon(t[:, [0, 2]]) for t in F]
tree = STRtree(polys)


def floor(x, z):
    p = Point(x, z)
    for i in tree.query(p):
        if polys[i].distance(p) < 1e-6:
            a, b_, c = F[i]
            m = np.cross(b_ - a, c - a)
            return a[1] - (m[0] * (x - a[0]) + m[2] * (z - a[2])) / m[1]
    return None


for k in ("round", "hex", "long", "aviary"):
    q = Polygon(pens[k])
    x0, z0, x1, z1 = q.bounds
    h = [floor(x, z) for x in np.arange(x0, x1, 60) for z in np.arange(z0, z1, 60) if q.contains(Point(x, z))]
    print("pen", k, "floor", round(min(h), 1), "to", round(max(h), 1))
W = []
for k, v in tri.items():
    if k.startswith("col_wall"):
        assert abs(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])[:, 1]).max() < 1, k
        for t in v:
            s = LineString(t[:, [0, 2]])
            W.append(s)
wt = STRtree(W)
STEP, R = 50, 45
ok = lambda x, z: floor(x, z) is not None and wt.query_nearest(Point(x, z), return_distance=True)[1][0] > R
s0 = (10000, 12950)
seen, todo = {s0}, deque([s0])
assert ok(*s0)
while todo:
    x, z = todo.popleft()
    for q in ((x + STEP, z), (x - STEP, z), (x, z + STEP), (x, z - STEP)):
        if q not in seen and ok(*q):
            seen.add(q)
            todo.append(q)
S = np.array(list(seen))
print("reachable from the entrance", len(S), "steps; x", S[:, 0].min(), S[:, 0].max(), "z", S[:, 1].min(), S[:, 1].max())
for e in layout["enclosures"]:
    d = np.hypot(S[:, 0] - e["gate"][0], S[:, 1] - e["gate"][2]).min()
    print("gate", e["id"], "nearest step", round(float(d)))
    assert d < 80
print("heights", round(float(F[:, :, 1].min())), round(float(F[:, :, 1].max())))
print("ALL CHECKS PASSED")
