# Small low-poly mesh kit for the ranch: primitives in game axes (x, y up, z), baked shading, glTF export through Blender.
# SPDX-License-Identifier: GPL-3.0-or-later
import math
import random

import numpy as np

V = lambda *a: np.array(a, float)
SUN = V(-0.50, 0.78, 0.48) / np.linalg.norm(V(-0.50, 0.78, 0.48))  # the terrain's
WARM = V(0.62, 0.53, 0.36)
COOL = V(0.74, 0.79, 0.90)
# average colour of each texture, used while the picture does not exist yet
PLAIN = {
    "wood_log": (0.42, 0.29, 0.19), "wood_end": (0.74, 0.58, 0.37), "wood_planks": (0.58, 0.41, 0.25), "wicker": (0.66, 0.50, 0.27),
    "rope": (0.75, 0.65, 0.44), "iron": (0.33, 0.35, 0.39), "thatch": (0.66, 0.53, 0.29), "roof_wood": (0.45, 0.30, 0.21),
    "hay": (0.82, 0.68, 0.32), "stonewall": (0.52, 0.52, 0.51), "rock": (0.48, 0.48, 0.50), "snow": (0.93, 0.95, 0.99),
    "mushroom": (0.75, 0.35, 0.22), "net_a": (0.7, 0.62, 0.45), "picto": (0.7, 0.55, 0.35), "water_t": (0.25, 0.45, 0.5), "sign": (0.7, 0.55, 0.35),
    "straw": (0.78, 0.66, 0.36), "driftwood": (0.70, 0.66, 0.58),
}


def unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else V(0, 1, 0)


class Frame:
    """Local axes: x along u, y up, z along w (both horizontal unit vectors), with an optional lean."""

    def __init__(self, o=(0, 0, 0), yaw=0.0, u=None, w=None, lean=(0, 0)):
        self.o = np.asarray(o, float)
        if u is None:
            u = V(math.cos(yaw), 0, math.sin(yaw))
            w = V(-math.sin(yaw), 0, math.cos(yaw))
        up = unit(V(0, 1, 0) + lean[0] * np.asarray(u) + lean[1] * np.asarray(w))
        self.m = np.array([u, up, w], float)

    def p(self, a):
        return self.o + np.asarray(a, float) @ self.m

    def d(self, a):
        return np.asarray(a, float) @ self.m


class Mesh:
    """Triangles of one glTF node; every corner keeps its normal, its shading sample point and its texture coordinates."""

    def __init__(self, name, ground, **extras):
        self.name, self.ground, self.extras = name, ground, extras
        self.fr = Frame()
        self.faces = []
        self.south_only = not name.startswith("prop_gate")  # a gate will turn one day
        self.tint = V(1, 1, 1)

    def at(self, *a, **k):
        self.fr = Frame(*a, **k)
        return self

    def tris(self):
        return sum(len(f["p"]) - 2 for f in self.faces)

    def unseen(self, out):
        """Is a side of a closed shape turned away from the town camera?  It always looks to -z, 45 degrees either way, a little down."""
        n = unit(self.fr.d(out))
        return self.south_only and math.hypot(n[0], n[2]) > 0.3 and max(n @ unit(V(math.sin(a), y, math.cos(a))) for a in (-0.85, -0.4, 0, 0.4, 0.85) for y in (0.0, 0.5)) < 0.02

    def face(self, pts, mat, uv, out, normals=None, samples=None, tint=None, world=False):
        P = [np.asarray(p, float) if world else self.fr.p(p) for p in pts]
        out = np.asarray(out, float) if world else self.fr.d(out)
        n = np.zeros(3)
        for a, b in zip(P, P[1:] + P[:1]):  # Newell
            n += np.cross(a, b)
        if np.linalg.norm(n) < 1e-3:
            return
        n = unit(n)
        uv = [tuple(t) for t in uv]
        N = [unit(x if world else self.fr.d(x)) for x in normals] if normals is not None else None
        S = [np.asarray(s, float) if world else self.fr.p(s) for s in samples] if samples is not None else None
        if n @ out < 0:
            P, uv, n = P[::-1], uv[::-1], -n
            N = N[::-1] if N else None
            S = S[::-1] if S else None
        if N is None:
            N = [n] * len(P)
        if S is None:
            c = sum(P) / len(P)
            S = [p + (c - p) * 0.16 for p in P]
        self.faces.append(dict(p=P, uv=uv, n=N, s=S, mat=mat, fn=n, tint=self.tint * (V(1, 1, 1) if tint is None else np.asarray(tint, float))))

    def quad(self, a, b, c, d, mat, out, tile=150.0, uv=None, both=False, tint=None, turn=False):
        """a-b is the bottom edge, d-c the top edge. tile = units per texture repeat, uv = (u0, v0, u1, v1) to set it directly."""
        a, b, c, d = (np.asarray(x, float) for x in (a, b, c, d))
        if uv is None:
            su = max(np.linalg.norm(b - a), np.linalg.norm(c - d)) / tile
            sv = max(np.linalg.norm(d - a), np.linalg.norm(c - b)) / tile
            su, sv = min(su, 3.7), min(sv, 3.7)
            uv = (0.5 - su / 2, 0.5 - sv / 2, 0.5 + su / 2, 0.5 + sv / 2)
        u0, v0, u1, v1 = uv
        t = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        if turn:
            t = [(y, x) for x, y in t]
        if both:
            self.sheet([a, b, c, d], mat, t, out, tint)
        else:
            self.face([a, b, c, d], mat, t, out, tint=tint)

    def sheet(self, pts, mat, uv, out, tint=None):
        """Thin sheet: one face, the game draws both sides of everything."""
        self.face(pts, mat, uv, out, tint=tint)

    def hexa(self, lo, hi, mats, skip="b", tile=150.0, tint=None, turn=False):
        """Eight-corner block: lo and hi are 4 corners in the same turning order. mats: one name or {side: name}; sides 0..3, t, b."""
        lo, hi = [np.asarray(p, float) for p in lo], [np.asarray(p, float) for p in hi]
        c = (sum(lo) + sum(hi)) / 8
        get = (lambda k: mats) if isinstance(mats, str) else (lambda k: mats.get(k, mats["*"]))
        for i in range(4):
            if str(i) in skip:
                continue
            j = (i + 1) % 4
            m = (lo[i] + lo[j] + hi[i] + hi[j]) / 4
            if self.unseen(unit(np.cross(lo[j] - lo[i], hi[i] - lo[i])) * (1 if np.cross(lo[j] - lo[i], hi[i] - lo[i]) @ (m - c) > 0 else -1)):
                continue
            self.quad(lo[i], lo[j], hi[j], hi[i], get(str(i)), m - c, tile, tint=tint, turn=turn)
        if "t" not in skip:
            self.quad(hi[0], hi[1], hi[2], hi[3], get("t"), sum(hi) / 4 - c, tile, tint=tint, turn=turn)
        if "b" not in skip:
            self.quad(lo[0], lo[1], lo[2], lo[3], get("b"), sum(lo) / 4 - c, tile, tint=tint, turn=turn)

    def box(self, c, size, mats, skip="b", yaw=0.0, top=1.0, tile=150.0, tint=None, turn=False, shift=(0, 0)):
        """Block centred on c in x and z and standing on c[1]. top: size of the upper face, shift: its offset. Sides: 0 -z, 1 +x, 2 +z, 3 -x."""
        sx, sy, sz = size
        co, si = math.cos(yaw), math.sin(yaw)

        def ring(y, k, o):
            r = []
            for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                x, z = x * sx / 2 * k, z * sz / 2 * k
                r.append(V(c[0] + x * co - z * si + o[0], c[1] + y, c[2] + x * si + z * co + o[1]))
            return r

        self.hexa(ring(0, 1, (0, 0)), ring(sy, top, shift), mats, skip, tile, tint, turn)

    def tube(self, pts, radii, n=5, mat="wood_log", caps=(None, None), tile=150.0, roll=0.0, tint=None, flat=1.0, around=1.0, skip=()):
        """Log, pole or rope through pts. caps: texture of the first and last end, or None when that end is never seen.
        skip: facets left out because nothing can see them."""
        pts = [np.asarray(p, float) for p in pts]
        if np.isscalar(radii):
            radii = [radii] * len(pts)
        d = [unit(b - a) for a, b in zip(pts, pts[1:])]
        dirs = [d[0]] + [unit(a + b) for a, b in zip(d, d[1:])] + [d[-1]]
        ref = V(1, 0, 0) if abs(d[0][1]) > 0.8 else V(0, 1, 0)
        ring, norm = [], []
        for p, r, t in zip(pts, radii, dirs):
            x = unit(ref - t * (ref @ t))
            y = np.cross(t, x)
            angs = [math.tau * k / n + roll for k in range(n + 1)]
            dirsn = [x * math.cos(a) + y * math.sin(a) * flat for a in angs]
            ring.append([p + q * r for q in dirsn])
            norm.append([unit(q) for q in dirsn])
        lens = [0.0]
        for a, b in zip(pts, pts[1:]):
            lens.append(lens[-1] + np.linalg.norm(b - a) / tile)
        k = min(1.0, 3.7 / max(lens[-1], 1e-6))
        vs = [0.5 - lens[-1] * k / 2 + q * k for q in lens]
        total = pts[-1] - pts[0]
        samp = []
        for i, r in enumerate(ring):
            pull = total * (0.12 if i == 0 else -0.12 if i == len(ring) - 1 else 0)
            samp.append([q + pull for q in r])
        for i in range(len(pts) - 1):
            for j in range(n):
                if j in skip:
                    continue
                out = norm[i][j] + norm[i][j + 1]
                if self.unseen(out):
                    continue
                self.face([ring[i][j], ring[i][j + 1], ring[i + 1][j + 1], ring[i + 1][j]], mat,
                          [(j / n * around, vs[i]), ((j + 1) / n * around, vs[i]), ((j + 1) / n * around, vs[i + 1]), (j / n * around, vs[i + 1])], out,
                          [norm[i][j], norm[i][j + 1], norm[i + 1][j + 1], norm[i + 1][j]],
                          [samp[i][j], samp[i][j + 1], samp[i + 1][j + 1], samp[i + 1][j]], tint)
        disc = [(0.5 + 0.48 * math.cos(math.tau * j / n), 0.5 + 0.48 * math.sin(math.tau * j / n)) for j in range(n)]
        for end, cap in ((0, caps[0]), (-1, caps[1])):
            if cap and radii[end] > 0.5:
                self.face(ring[end][:n], cap, disc, dirs[end] * (1 if end else -1), tint=tint)

    def cone(self, c, r, h, n, mat, tip=(0, 0), roll=0.0, rim=0.0, tile=None, tint=None, under=None):
        """Pointed roof, heap or mushroom cap; rim = depth of a short skirt under the edge."""
        c = np.asarray(c, float)
        apex = c + V(tip[0], h, tip[1])
        for j in range(n):
            a0, a1 = (math.tau * (j + k) / n + roll for k in (0, 1))
            d0, d1 = V(math.cos(a0), 0, math.sin(a0)), V(math.cos(a1), 0, math.sin(a1))
            p0, p1 = c + d0 * r, c + d1 * r
            if tile:
                w, l = np.linalg.norm(p1 - p0) / tile / 2, math.hypot(r, h) / tile
                uv = [(0.5 - w, 0.5 - l / 2), (0.5 + w, 0.5 - l / 2), (0.5, 0.5 + l / 2)]
            else:
                uv = [(0.5 + d[0] * 0.48, 0.5 + d[2] * 0.48) for d in (d0, d1)] + [(0.5, 0.5)]
            up = V(0, r / max(h, 1), 0)
            self.face([p0, p1, apex], mat, uv, d0 + d1 + up, [d0 + up, d1 + up, V(0, 1, 0)], tint=tint)
            if rim:
                q = V(0, rim, 0)
                self.quad(p0 - q, p1 - q, p1, p0, mat, d0 + d1, tile or 150, tint=tint)
        if under:
            b = c - V(0, rim, 0)
            a = [math.tau * k / n + roll for k in range(n)]
            self.face([b + V(math.cos(t), 0, math.sin(t)) * r for t in a], under, [(0.5 + 0.9 * math.cos(t), 0.5 + 0.9 * math.sin(t)) for t in a],
                      V(0, -1, 0), tint=tint)


def bake(meshes, ground, rays=28, seed=5):
    """Sun (soft), sky occlusion and darkening near the ground, multiplied into one colour per corner."""
    from mathutils.bvhtree import BVHTree
    rng = random.Random(seed)
    verts, polys = [], []
    for m in meshes:
        for f in m.faces:
            if f["mat"].endswith(("_a", "_t")):
                continue
            polys.append(list(range(len(verts), len(verts) + len(f["p"]))))
            verts += [tuple(p) for p in f["p"]]
    tree = BVHTree.FromPolygons(verts, polys)
    hemi = []
    for k in range(rays):
        z = math.sqrt((k + 0.5) / rays)
        a = k * 2.399963
        r = math.sqrt(1 - z * z)
        hemi.append((r * math.cos(a), r * math.sin(a), z))
    suns = [unit(SUN + 0.16 * V(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))) for _ in range(14)]
    memo = {}

    def light(s, n):
        key = (tuple(np.round(s, 1)), tuple(np.round(n, 2)))
        if key in memo:
            return memo[key]
        o = tuple(s + n * 3.0)
        x = unit(np.cross(n, V(0.3, 0.9, 0.2) if abs(n[1]) < 0.9 else V(1, 0, 0)))
        y = np.cross(n, x)
        sky = 0.0
        for a, b, c in hemi:
            d = x * a + y * b + n * c
            if tree.ray_cast(o, tuple(d), 260.0)[0] is None:
                sky += 1.0 if d[1] > -0.05 else 0.6
        sky /= rays
        sun = max(0.0, n @ SUN)
        if sun > 0:
            sun *= sum(tree.ray_cast(o, tuple(d), 900.0)[0] is None for d in suns) / len(suns)
        h = max(0.0, s[1] - ground(s[0], s[2]))
        t = min(1.0, h / 45.0)
        contact = 0.66 + 0.34 * t * t * (3 - 2 * t)
        col = (COOL * (0.42 + 0.58 * sky) * (0.88 + 0.12 * n[1]) + WARM * sun) * contact
        memo[key] = col
        return col

    for m in meshes:
        for f in m.faces:
            thin = f["mat"].endswith("_a")
            f["c"] = [np.clip((COOL * 0.9 + WARM * 0.55 if thin else light(s, n)) * f["tint"], 0.12, 1.0) for s, n in zip(f["s"], f["n"])]


def to_blender(meshes, walls, have_texture):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mats = {}

    def material(name):
        if name not in mats:
            mt = bpy.data.materials.new("tex_" + name)
            mt.use_nodes = True
            col = (1, 1, 1) if have_texture(name) else PLAIN.get(name, (0.8, 0.2, 0.8))
            mt.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*col, 1)
            mt.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 1
            mt.use_backface_culling = True
            mats[name] = mt
        return mats[name]

    def add(name, faces, colours, extras=None):
        verts, index, polys = [], {}, []
        for f in faces:
            idx = []
            for p in f["p"]:
                key = tuple(round(float(q), 1) for q in p)
                if key not in index:
                    index[key] = len(verts)
                    verts.append((key[0], -key[2], key[1]))
                idx.append(index[key])
            polys.append(idx)
        me = bpy.data.meshes.new(name)
        good = [i for i, p in enumerate(polys) if len(set(p)) == len(p)]
        me.from_pydata(verts, [], [polys[i] for i in good])
        if colours:
            names = sorted({f["mat"] for f in faces})
            for n in names:
                me.materials.append(material(n))
            uv = me.uv_layers.new(name="UVMap")
            ca = me.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
            li = 0
            for q, i in enumerate(good):
                f = faces[i]
                me.polygons[q].material_index = names.index(f["mat"])
                for t, c in zip(f["uv"], f["c"]):
                    uv.data[li].uv = t
                    ca.data[li].color = (*[round(float(v), 3) for v in c[:3]], float(c[3]) if len(c) > 3 else 1)
                    li += 1
            me.color_attributes.active_color = ca
            me.color_attributes.render_color_index = 0
        ob = bpy.data.objects.new(name, me)
        for k, v in (extras or {}).items():
            ob[k] = v
        bpy.context.scene.collection.objects.link(ob)

    for m in meshes:
        add(m.name, m.faces, True, m.extras)
    for name, quads in walls.items():
        add(name, [dict(p=q) for q in quads], False)


def export(path):
    import bpy
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.mode_set(mode="OBJECT") if bpy.context.object else None
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_yup=True, export_normals=False, export_tangents=False,
                              export_materials="EXPORT", export_vertex_color="ACTIVE", export_all_vertex_colors=False,
                              export_extras=True, export_animations=False, export_apply=False)
