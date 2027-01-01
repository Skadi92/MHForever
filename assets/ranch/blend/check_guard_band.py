# Counts the triangles the console would drop although they are on screen: a corner in front of the near plane (30) whose projection
# leaves the 4096x4096 drawing window takes the whole triangle away.  Tries many hunter positions with a 490-behind camera.
#   venv/bin/python assets/ranch/blend/check_guard_band.py <terrain.glb>
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
import struct
import sys

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep


def load(path):
    b = open(path, "rb").read()
    n = struct.unpack_from("<I", b, 12)[0]
    g, blob = json.loads(b[20:20 + n]), b[28 + n:]

    def acc(i):
        a = g["accessors"][i]
        v = g["bufferViews"][a["bufferView"]]
        t, k = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[a["componentType"]], {"SCALAR": 1, "VEC3": 3}[a["type"]]
        return np.frombuffer(blob, t, a["count"] * k, v.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, k)
    out = {}
    for nd in g["nodes"]:
        for p in g["meshes"][nd["mesh"]]["primitives"]:
            out.setdefault(nd["name"], []).append(acc(p["attributes"]["POSITION"])[acc(p["indices"]).ravel()].reshape(-1, 3, 3).astype(float))
    return {k: np.concatenate(v) for k, v in out.items()}


BARY = np.array([(i / 7, j / 7, (7 - i - j) / 7) for i in range(8) for j in range(8 - i)])


def dropped(t, eye, look, f=291.7):
    d = np.subtract(look, eye)
    d = d / np.linalg.norm(d)
    r = np.cross(d, (0, 1, 0))
    r /= np.linalg.norm(r)
    v = (t - eye) @ np.array((r, np.cross(r, d), d)).T
    z = v[..., 2]
    far = (z > 30) & ((abs(v[..., 0]) * f > 2048 * z) | (abs(v[..., 1]) * f > 2048 * z))
    c = np.nonzero(far.any(1))[0]
    if not len(c):
        return c, 0.0
    n = np.cross(t[c, 1] - t[c, 0], t[c, 2] - t[c, 0])
    c = c[((eye - t[c, 0]) * n).sum(1) > 0]
    s = np.einsum("bk,tkc->tbc", BARY, v[c])
    on = (s[..., 2] > 30) & (abs(s[..., 0]) * f < 240 * s[..., 2]) & (abs(s[..., 1]) * f < 136 * s[..., 2])
    return c[on.any(1)], 0.0


if __name__ == "__main__":
    T = load(sys.argv[1])
    F = T["col_floor_valley"]
    rim = unary_union([LineString(t[:, [0, 2]]).buffer(1) for t in T["col_wall_valley"]])  # the hunter stays inside, the camera too
    INSIDE = prep(Polygon(max(getattr(rim, "geoms", [rim]), key=lambda q: q.area).interiors[0]).buffer(-30))
    g = np.random.default_rng(1)
    parts = {k: v for k, v in T.items() if k.startswith("static_")}
    for name, (h, back, lk) in {"low (145, 490)": (145, 490, 170), "usual (270, 490)": (270, 490, 170), "farm (306, 624)": (306, 624, 185)}.items():
        tot, bad, n = dict.fromkeys(parts, 0), dict.fromkeys(parts, 0), 0
        while n < 1500:
            t = F[g.integers(len(F))]
            p = (g.dirichlet((1, 1, 1)) @ t)
            a = g.uniform(0, math.tau)
            e = p + (math.cos(a) * back, 0, math.sin(a) * back)
            if not INSIDE.contains(Point(e[0], e[2])) or not INSIDE.contains(Point(p[0], p[2])):
                continue
            n += 1
            for k, v in parts.items():
                c, _ = dropped(v, e + (0, h, 0), p + (0, lk, 0))
                tot[k] += len(c)
                bad[k] += bool(len(c))
        print(name, {k[7:]: f"{100 * bad[k] / n:.1f} % of views" for k in parts})
