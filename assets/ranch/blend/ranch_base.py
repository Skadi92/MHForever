# Fence lines, ground height, collision walls and small pieces shared by the ranch's pens and plaza.
# SPDX-License-Identifier: GPL-3.0-or-later
import math
import os
import random

import numpy as np

import ranch_pictos as pictos
from pen_outlines import outline
from ranch_mesh import Frame, Mesh, V, unit

FRESH = (1.0, 0.86, 0.66)  # new, pale wood: driftwood texture warmed up
DARK = (0.72, 0.66, 0.64)
DARKER = (0.5, 0.46, 0.46)
GATE = {"round": 210, "hex": 220, "pond": 210, "terraces": 220, "long": 300, "aviary": 170}  # opening between the gate posts


class Ground:
    """Height of the terrain's collision floor, 0 while there is no terrain."""

    def __init__(self, path):
        self.tree = None
        if not os.path.exists(path):
            return
        import bpy
        from mathutils.bvhtree import BVHTree
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=path)
        verts, polys = [], []
        for ob in bpy.data.objects:
            if ob.type == "MESH" and ob.name.startswith("col_floor"):
                base = len(verts)
                verts += [ob.matrix_world @ v.co for v in ob.data.vertices]
                polys += [[base + i for i in p.vertices] for p in ob.data.polygons]
        if polys:
            self.tree = BVHTree.FromPolygons(verts, polys)

    def __call__(self, x, z):
        if self.tree:
            hit = self.tree.ray_cast((x, -z, 3000), (0, 0, -1))[0]
            if hit:
                return hit[2]
        return 0.0


class Pen:
    """Fence line of a pen cut open at its gate."""

    def __init__(self, data):
        self.id = data["id"]
        self.c = V(data["center"][0], 0, data["center"][2])
        line = [V(x, 0, z) for x, z in outline(data)]
        g = V(data["gate"][0], 0, data["gate"][2])
        best = None
        for i, a in enumerate(line):
            b = line[(i + 1) % len(line)]
            t = min(1, max(0, (g - a) @ (b - a) / ((b - a) @ (b - a))))
            d = np.linalg.norm(a + (b - a) * t - g)
            if best is None or d < best[0]:
                best = (d, i, a + (b - a) * t)
        _, i, self.gate = best
        ring = [self.gate] + line[i + 1:] + line[:i + 1] + [self.gate]
        ring = [p for k, p in enumerate(ring) if k == 0 or np.linalg.norm(p - ring[k - 1]) > 1]
        half = GATE[self.id] / 2
        self.line = self._cut(self._cut(ring, half)[::-1], half)[::-1]
        self.u = unit(self.line[0] - self.line[-1])  # along the fence, walking round the pen
        self.w = V(self.u[2], 0, -self.u[0])  # outward
        if self.w @ (self.gate - self.c) < 0:
            self.w = -self.w
        self.a, self.b = self.line[-1], self.line[0]  # the two sides of the opening

    @staticmethod
    def _cut(pts, d):
        for k, (a, b) in enumerate(zip(pts, pts[1:])):
            n = np.linalg.norm(b - a)
            if n > d:
                return [a + (b - a) * d / n] + pts[k + 1:]
            d -= n
        return pts

    def posts(self, step, corner=12):
        """Points along the fence about `step` apart; corners sharper than `corner` degrees are always kept."""
        runs, run = [], [self.line[0]]
        for k in range(1, len(self.line)):
            run.append(self.line[k])
            last = k == len(self.line) - 1
            if not last:
                d0, d1 = unit(self.line[k] - self.line[k - 1]), unit(self.line[k + 1] - self.line[k])
                last = d0 @ d1 < math.cos(math.radians(corner))
            if last:
                runs.append(run)
                run = [self.line[k]]
        out = [self.line[0]]
        for run in runs:
            seg = [np.linalg.norm(b - a) for a, b in zip(run, run[1:])]
            n = max(1, round(sum(seg) / step))
            for q in range(1, n + 1):
                want, k = sum(seg) * q / n, 0
                while k < len(seg) - 1 and want > seg[k]:
                    want -= seg[k]
                    k += 1
                out.append(run[k] + (run[k + 1] - run[k]) * min(1, want / seg[k]))
        return out

    def normals(self, pts):
        out = []
        for k in range(len(pts)):
            t = unit(pts[min(k + 1, len(pts) - 1)] - pts[max(k - 1, 0)])
            out.append(V(t[2], 0, -t[0]))
        return out


class Base:
    def __init__(self, layout, ground):
        self.g = ground
        self.layout = layout
        self.pens = {p["id"]: Pen(p) for p in layout["enclosures"]}
        self.data = {p["id"]: p for p in layout["enclosures"]}
        self.meshes, self.walls, self.solids, self.snows = [], {}, [], []
        self.r = random.Random(11)

    def j(self, a):
        return self.r.uniform(-a, a)

    def mesh(self, name, **extras):
        m = Mesh(name, self.g, **extras)
        self.meshes.append(m)
        return m

    def off_brook(self, pts, keep=100):
        """Moves the posts standing in the brook along the fence to its banks; the ropes cross over the water."""
        if "brook" not in self.layout:
            return pts
        line = [V(x, 0, z) for x, z in self.layout["brook"]["points"]]
        keep = max(keep, self.layout["brook"]["width"] / 2 + 30)
        out = list(pts)
        for k in range(1, len(pts) - 1):
            for a, b in zip(line, line[1:]):
                t = min(1, max(0, (out[k] - a) @ (b - a) / ((b - a) @ (b - a))))
                away = out[k] - (a + (b - a) * t)
                d = np.linalg.norm(away)
                if d < keep:
                    side = pts[k + 1] - out[k]
                    if side @ away < 0:
                        side = pts[k - 1] - out[k]
                    out[k] = out[k] + unit(side) * (keep - d)
        return out

    def gate_mesh(self, pen):
        m = self.mesh("prop_gate_" + pen.id, hinge=[round(float(v), 1) for v in self.up(pen.a)])
        m.fr = self.gate_frame(pen)
        return m

    def up(self, p, h=0.0):
        """Point of the (x, z) plane raised to h above the ground."""
        return V(p[0], self.g(p[0], p[2]) + h, p[2])

    def gate_frame(self, pen):
        return Frame(self.up(pen.gate), u=pen.u, w=pen.w)

    # ---- collision: vertical quads, facing the side the hunter comes from ----
    def face(self, dst, a, b, height=260):
        lo = min(self.g(a[0], a[2]), self.g(b[0], b[2])) - 60
        hi = max(self.g(a[0], a[2]), self.g(b[0], b[2])) + height
        dst.append([V(a[0], hi, a[2]), V(b[0], hi, b[2]), V(b[0], lo, b[2]), V(a[0], lo, a[2])])

    def solid(self, name, c, size, yaw=0.0):
        f = Frame(c, yaw)
        sx, sz = size[0] / 2, size[1] / 2
        self._ring(name, [f.p((x * sx, 0, z * sz)) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))])

    def round_solid(self, name, c, r, n=8):
        self._ring(name, [V(c[0] + r * math.cos(math.tau * k / n), 0, c[2] + r * math.sin(math.tau * k / n)) for k in range(n)])

    def _ring(self, name, pts):
        area = sum(a[0] * b[2] - b[0] * a[2] for a, b in zip(pts, pts[1:] + pts[:1]))
        if area < 0:
            pts = pts[::-1]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.face(self.walls.setdefault("col_wall_" + name, []), a, b)
        self.solids.append((name, pts))

    def fence_wall(self, pen, step, half):
        """Two rings of walls, one on each face of the fence; the gate has its own node, so that it can go away."""
        pts = pen.posts(step)
        nor = []
        for k, p in enumerate(pts):  # mitred offsets
            t0 = unit(p - pts[k - 1]) if k else unit(pts[1] - p)
            t1 = unit(pts[k + 1] - p) if k < len(pts) - 1 else t0
            n = unit(V(t0[2] + t1[2], 0, -t0[0] - t1[0]))
            nor.append(n / max(0.5, n @ V(t0[2], 0, -t0[0])))
        out, inn = [p + n * half for p, n in zip(pts, nor)], [p - n * half for p, n in zip(pts, nor)]
        quads = self.walls.setdefault("col_wall_pen_" + pen.id, [])
        gate = self.walls.setdefault("col_wall_gate_" + pen.id, [])
        for k in range(len(pts) - 1):
            self.face(quads, out[k], out[k + 1])
            self.face(quads, inn[k + 1], inn[k])
        self.face(gate, out[-1], out[0])
        self.face(gate, inn[0], inn[-1])
        # the two ends of the fence, met only when a gate is open
        self.face(quads, inn[0], out[0])
        self.face(quads, out[-1], inn[-1])

    # ---- shared pieces ----
    def snow(self, m, roof, u=(0, 1), v=(0.02, 0.98)):
        """Snow on a roof panel: the panel's own four corners again (two along the eave, two along the ridge), with a cut-out picture.
        Same corners, same depth: nothing can flicker. Kept in a last node of its own, drawn after every roof."""
        uv = [(u[0], v[0]), (u[1], v[0]), (u[1], v[1]), (u[0], v[1])]
        self.snows.append(([m.fr.p(p) for p in roof], uv, m.fr.d(V(0, 1, 0))))

    def shades(self):
        """Soft shadows on the ground: under what stands alone, and along the fences.  Under half opacity: the stage has to keep low alphas
        (a byte the program sets); without it they are simply not drawn."""
        m = self.mesh("water_d_shade")
        dark, fall = V(0.10, 0.14, 0.16), V(0.50 / 0.78, 0, -0.48 / 0.78)
        up = V(0, 1, 0)

        def put(pts, alpha):
            m.face([self.up(p, 4) for p in pts], "snow", [(p[0] / 300 % 1 * 0.1, p[2] / 300 % 1 * 0.1) for p in pts], up, tint=dark, world=True)
            m.faces[-1]["alpha"] = alpha if np.allclose(m.faces[-1]["p"][0], self.up(pts[0], 4)) else alpha[::-1]

        from shapely.geometry import MultiPoint
        tall = {"well": 120, "shed": 190, "board": 130, "item_box": 70, "cart": 80, "bales": 90, "barrels": 80, "logs": 90, "arch": 260, "long_stable": 190, "hex_leanto": 170, "round_feeder": 150, "hex_logs": 90, "haystack": 90, "trough": 40,
                "terraces_shelter": 60}
        for name, pts in self.solids + [("aviary", [V(p[0], 0, p[2]) for p in self.pens["aviary"].line])]:
            h = 260 if name == "aviary" else tall.get(name)
            if not h:
                continue
            c = sum(pts) / len(pts)
            base = [c + (p - c) * 1.18 for p in pts]
            hull = list(MultiPoint([(p[0], p[2]) for q in base for p in (q, q + fall * h)]).convex_hull.simplify(25).exterior.coords)[:-1]
            inner = c + fall * h * 0.35
            ring = [V(x, 0, z) for x, z in hull]
            for a, b in zip(ring, ring[1:] + ring[:1]):
                mid = [inner + (q - inner) * 0.62 for q in (a, b)]
                put([inner, mid[0], mid[1]], [0.78, 0.70, 0.70])
                put([mid[0], a, b, mid[1]], [0.70, 0.0, 0.0, 0.70])
        for pen in self.pens.values():
            if pen.id in ("aviary", "pond"):
                continue
            pts = pen.posts(330)
            nor = pen.normals(pts)
            wide = {"round": 90, "hex": 80, "long": 60, "terraces": 90}[pen.id]
            for k in range(len(pts) - 1):
                a, b = pts[k], pts[k + 1]
                out = unit(nor[k] + nor[k + 1])
                side = 1 if out @ fall > 0 else -1
                lean = abs(out @ unit(fall))
                if lean < 0.25:
                    continue
                put([a, b, b + nor[k + 1] * side * wide * lean, a + nor[k] * side * wide * lean], [0.62, 0.62, 0.0, 0.0])

    def lay_snow(self):
        m = self.mesh("prop_zz_snow")
        for pts, uv, up in self.snows:
            m.face(pts, "snow_roof_a", uv, up, tint=(1.0, 1.02, 1.05), world=True)

    def sign(self, m, pen, c, w=124, h=108, ropes=0.0, lean=0.0):
        """Hanging board with the pen's pictogram on both faces; c = middle of the board in the gate's axes."""
        x, y, z = c
        k = lean
        lo = [V(x - w / 2, y - h / 2 + k, z - 6), V(x + w / 2, y - h / 2 - k, z - 6), V(x + w / 2, y - h / 2 - k, z + 6), V(x - w / 2, y - h / 2 + k, z + 6)]
        hi = [p + V(0, h, 0) for p in lo]
        m.hexa(lo, hi, "wood_planks", skip="02", tint=DARK)
        u0, v0, u1, v1 = pictos.uv(pen)
        if np.cross(m.fr.m[0], m.fr.m[1]) @ m.fr.m[2] < 0:  # fence axes turn the other way round: keep the drawing unmirrored
            u0, u1 = u1, u0
        uv = (u0, v0, u1, v1)
        bright = (1.12, 1.12, 1.12)
        m.quad(lo[3], lo[2], hi[2], hi[3], "picto", V(0, 0, 1), uv=uv, tint=bright)
        m.quad(lo[1], lo[0], hi[0], hi[1], "picto", V(0, 0, -1), uv=uv, tint=bright)
        if ropes:
            for s in (-1, 1):
                m.tube([V(x + s * w * 0.34, y + h / 2 - k * s - 2, z), V(x + s * w * 0.32, y + h / 2 + ropes, z)], 4, 3, "rope", tile=64)

    def bucket(self, m, c, yaw=0.0):
        c = np.asarray(c, float)
        m.tube([c, c + V(0, 36, 0)], [17, 23], 6, "wood_planks", around=2, roll=yaw)
        m.face([c + V(21 * math.cos(t), 28, 21 * math.sin(t)) for t in (math.tau * k / 6 + yaw for k in range(6))], "iron", [(0.5, 0.5)] * 6, V(0, 1, 0), tint=(0.8, 1.0, 1.25))
