# The six pens, each with its own way of building a fence, its gate and what stands inside.
# SPDX-License-Identifier: GPL-3.0-or-later
import math

import numpy as np

from ranch_base import DARK, DARKER, FRESH, GATE, Base
from ranch_mesh import Frame, V, unit


class Pens(Base):
    def build_pens(self):
        self.round_pen()
        self.hex_pen()
        self.pond_pen()
        self.terraces_pen()
        self.long_pen()
        self.aviary()

    # ---- round pen: woven wicker, hay feeder under a thatched hat ----
    def round_pen(self):
        pen = self.pens["round"]
        m = self.mesh("prop_pen_round_fence")
        pts = pen.posts(285)
        nor = pen.normals(pts)
        for k, p in enumerate(pts):
            if k in (0, len(pts) - 1):
                continue
            h = 122 + self.j(13)
            b = self.up(p, -12)
            m.tube([b, b + V(self.j(9), h + 12, self.j(9))], [15, 12], 5, "wood_log", (None, "snow" if k % 4 == 1 else "wood_end"), roll=self.r.random())
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            n = unit(nor[k] + nor[k + 1])
            mid = (a + b) / 2 + n * (15 if k % 2 else -15)
            row, hs = [a, mid, b], [88 + self.j(5), 76 + self.j(8), 88 + self.j(5)]
            for q in range(2):
                p0, p1, h0, h1 = row[q], row[q + 1], hs[q], hs[q + 1]
                L = np.linalg.norm(p1 - p0) / 110
                for side in (1, -1):
                    d = n * 7 * side
                    m.quad(self.up(p0, -8) + d, self.up(p1, -8) + d, self.up(p1, h1) + d, self.up(p0, h0) + d, "wicker", n * side, uv=(0, 0.05, L, 0.95))
            m.tube([self.up(p, h + 2) for p, h in zip(row, hs)], 12, 3, "rope", tile=70, tint=(0.9, 0.8, 0.64))
        # gate: a withy arch and a wicker leaf with crossed sticks
        m.fr = self.gate_frame(pen)
        half = GATE["round"] / 2
        arch = [V(-half - 6, -12, 0), V(-half - 14, 130, 0), V(-half * 0.62, 268, 0), V(0, 306, 0), V(half * 0.66, 262, 0), V(half + 12, 126, 0), V(half + 4, -12, 0)]
        m.tube(arch, [17, 15, 13, 12, 13, 15, 17], 5, "wood_log")
        m.tube([arch[1] + V(0, 30, 0), V(0, 226, 0), arch[5] + V(0, 30, 0)], 8, 4, "rope", tile=70, tint=(0.86, 0.76, 0.6))
        self.sign(m, "round", (4, 184, 16), 116, 102, lean=3)
        g = self.gate_mesh(pen)
        w = half - 12
        g.hexa([V(-w, 10, -6), V(w, 7, -6), V(w, 7, 6), V(-w, 10, 6)], [V(-w, 92, -6), V(w, 92, -6), V(w, 92, 6), V(-w, 92, 6)], "wicker", tile=110)
        g.tube([V(-w, 94, 0), V(0, 116, 0), V(w, 92, 0)], 9, 4, "wood_log", tint=DARK)
        for s in (-1, 1):
            g.face([V(-w, 92, s), V(w, 92, s), V(0, 114, s)], "wicker", [(0, 0), (1.6, 0), (0.8, 0.25)], V(0, 0, s))
            g.tube([V(-w * s, 14, 9 * s), V(w * s, 84, 9 * s)], 9, 4, "driftwood", ("wood_end", "wood_end"), tint=FRESH)
        self.fence_wall(pen, 360, 20)
        # feeder
        f = self.mesh("prop_pen_round_feeder")
        c = self.up(pen.c)
        f.at(c, 0.3)
        f.tube([V(0, -10, 0), V(5, 218, 3)], [17, 13], 5, "wood_log")
        f.tube([V(0, -6, 0), V(0, 62, 0)], [66, 92], 8, "wicker", tile=70, around=4)
        f.cone(V(0, 56, 0), 90, 62, 8, "hay", roll=0.2, tint=(1.7, 1.6, 1.3))
        f.tube([V(0, 60, 0), V(0, 74, 0)], 97, 8, "rope", tile=64, around=3)
        f.cone(V(5, 186, 3), 132, 78, 8, "thatch", tip=(9, 5), roll=0.15, rim=14, tile=120, under="thatch")
        f.tube([V(13, 254, 8), V(17, 286, 10)], [13, 5], 4, "rope", tile=64)
        self.round_solid("round_feeder", c, 98)

    # ---- hexagonal pen: dry stone, wooden rail, mushroom logs, lean-to ----
    def mushroom(self, m, p, out, r, stem=True):
        """Cap and stem growing from p in the direction out (local axes)."""
        top = p + unit(out) * r * 0.7 + V(0, r * 0.35, 0)
        if stem:
            m.tube([p - unit(out) * 3, top], [r * 0.34, r * 0.28], 3, "wood_end", tint=(1, 0.95, 0.85))
        m.cone(top - V(0, r * 0.12, 0), r, r * 0.75, 5, "mushroom", roll=self.r.random())

    def hex_pen(self):
        pen = self.pens["hex"]
        m = self.mesh("prop_pen_hex_wall")
        pts = pen.posts(225)

        def corner(p):
            return any(np.linalg.norm(p - q) < 2 for q in pen.line[1:-1])

        prev = None
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            t = unit(b - a)
            n = V(t[2], 0, -t[0])
            h = (64, 52, 70, 57, 61)[k % 5] + self.j(4)
            tilt = self.j(5)
            L = np.linalg.norm(b - a) / 150
            for s in (1, -1):
                m.quad(self.up(a, -10) + n * 30 * s, self.up(b, -10) + n * 30 * s, self.up(b, h - tilt) + n * 20 * s, self.up(a, h + tilt) + n * 20 * s, "stonewall", n * s,
                       uv=(k * 0.37 % 1, 0, k * 0.37 % 1 + L, 0.62))
            m.quad(self.up(a, h + tilt) + n * 20, self.up(b, h - tilt) + n * 20, self.up(b, h - tilt) - n * 20, self.up(a, h + tilt) - n * 20,
                   "snow" if k % 5 == 2 else "stonewall", V(0, 1, 0), uv=(0, 0, L, 0.3))
            if prev is not None and not corner(a) and abs(h + tilt - prev) > 2:
                y0, y1 = sorted((prev, h + tilt))
                m.quad(self.up(a, y0) - n * 20, self.up(a, y0) + n * 20, self.up(a, y1) + n * 20, self.up(a, y1) - n * 20, "stonewall",
                       t * (1 if prev > h + tilt else -1), uv=(0, 0, 0.3, 0.12))
            prev = h - tilt
            if k % 4 == 0:  # a loose stone lying on the wall
                p = a + (b - a) * (0.3 + 0.4 * self.r.random())
                m.box(self.up(p, h - 6), (46 + self.j(8), 20 + self.j(5), 34), "rock", yaw=math.atan2(t[2], t[0]) + self.j(0.4), top=0.7, tile=90)
        for p in pts[1:-1]:
            if corner(p):  # cairn at each corner
                m.tube([self.up(p, -12), self.up(p, 98) + V(self.j(5), 0, self.j(5))], [46, 27], 6, "stonewall",
                       (None, "snow" if self.r.random() < 0.5 else "rock"), around=2, roll=self.r.random())
        # rail on short sticks, from corner to corner
        corners = [pts[0]] + [p for p in pts[1:-1] if corner(p)] + [pts[-1]]
        for k, (a, b) in enumerate(zip(corners, corners[1:])):
            t = unit(b - a)
            n = V(t[2], 0, -t[0])
            cnt = max(1, round(np.linalg.norm(b - a) / 360))
            for q in range(cnt):
                p = a + (b - a) * (q + 0.5) / cnt
                m.tube([self.up(p, 46), self.up(p, 118 + self.j(4)) + n * 3], [12, 10], 4, "wood_log", (None, "wood_end"))
            a2, b2 = a + t * 8 - n * 8 * (k % 2), b - t * 4 + n * 8 * (k % 2)
            m.tube([self.up(a2, 108 + self.j(6)), self.up((a + b) / 2, 104), self.up(b2, 110 + self.j(6))], [15, 13, 12], 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        # gate: two stone pillars wearing mushroom caps, a plank door with a brace
        m.fr = self.gate_frame(pen)
        half = GATE["hex"] / 2
        for s in (-1, 1):
            h = 262 + 12 * s
            m.tube([V(s * (half + 24), -12, 0), V(s * (half + 18), h, 0)], [50, 31], 6, "stonewall", around=2, roll=0.3 * s)
            m.cone(V(s * (half + 18), h - 6, 0), 76, 58, 7, "mushroom", tip=(6 * s, 4), roll=0.2, under="wood_end", tint=(1.1, 0.95, 0.9))
        m.tube([V(-half - 12, 246, 0), V(half + 12, 252, 0)], [15, 13], 5, "wood_log")
        self.sign(m, "hex", (0, 178, 0), ropes=20, lean=-3)
        g = self.gate_mesh(pen)
        w = half - 12
        for k in range(4):  # four boards of uneven height
            x0, x1 = -w + k * w / 2 + 2, -w + (k + 1) * w / 2 - 2
            h = (104, 112, 99, 108)[k]
            g.hexa([V(x0, 8, -6), V(x1, 8, -6), V(x1, 8, 6), V(x0, 8, 6)], [V(x0, h, -6), V(x1, h + 3, -6), V(x1, h + 3, 6), V(x0, h, 6)], "wood_planks", tile=110)
        for s in (-1, 1):
            z0, z1 = sorted((6.5 * s, 15 * s))
            for y in (26, 78):
                lo = [V(-w + 4, y, z0), V(w - 4, y, z0), V(w - 4, y, z1), V(-w + 4, y, z1)]
                g.hexa(lo, [p + V(0, 15, 0) for p in lo], "driftwood", skip="b" + ("0" if s > 0 else "2"), tint=FRESH, turn=True)
            z = 13 * s
            g.quad(V(-w + 10, 41, z), V(-w + 34, 41, z), V(w - 10, 78, z), V(w - 34, 78, z), "driftwood", V(0, 0, s), tint=FRESH, turn=True)
        self.fence_wall(pen, 700, 32)
        # lean-to against the far side of the pen
        f = self.mesh("prop_pen_hex_feature")
        d = unit(pen.c - pen.gate)
        o = pen.c + d * (self.data["hex"]["radius"] * math.cos(math.pi / 6) - 150)
        f.fr = Frame(self.up(o), u=V(-d[2], 0, d[0]), w=d)
        for x in (-150, 150):
            f.tube([V(x, -10, -96), V(x + 6, 142, -96)], [15, 13], 5, "wood_log")
            f.tube([V(x, -10, 92), V(x, 214, 92)], [15, 13], 5, "wood_log")
        f.hexa([V(-142, 0, 88), V(142, 0, 88), V(142, 0, 98), V(-142, 0, 98)], [V(-142, 196, 88), V(142, 196, 88), V(142, 196, 98), V(-142, 196, 98)], "wood_planks", skip="bt13")
        f.hexa([V(-190, 128, -142), V(186, 138, -142), V(182, 222, 128), V(-186, 212, 128)], [V(-194, 146, -142), V(190, 156, -142), V(186, 242, 128), V(-190, 232, 128)],
               {"*": "roof_wood", "1": "wood_planks", "3": "wood_planks"}, skip="")
        self.snow(f, (V(-194, 146, -142), V(190, 156, -142), V(186, 242, 128), V(-190, 232, 128)), [(0, 1), (0.66, 1), (0.55, 0.6), (0.27, 0.55), (0, 0.8)], V(0, 1, -0.3))
        f.box(V(40, -4, 30), (170, 40, 74), "straw", top=0.72, tint=(1, 0.95, 0.85))
        self.solid("hex_leanto", o + d * 30, (390, 300), math.atan2(f.fr.m[0][2], f.fr.m[0][0]))
        # mushroom logs propped on a bar, and one lying down
        o = self.up(pen.c + V(-60, 0, 330))
        f.at(o, 0.25)
        for x in (-120, 120):
            f.tube([V(x - 10, -8, 22), V(x + 6, 104, -6)], [11, 9], 4, "wood_log", (None, "wood_end"))
        f.tube([V(-148, 90, 0), V(146, 94, 0)], 10, 4, "wood_log", ("wood_end", "wood_end"))
        for k, x in enumerate((-88, -26, 36, 92)):
            s = 1 if k % 2 else -1
            lo, hi = V(x + self.j(12), -6, 74 * s), V(x, 138 + self.j(10), -28 * s)
            f.tube([lo, hi], [26, 23], 5, "wood_log", (None, "wood_end"), roll=0.3)
            for t, dx in ((0.36, 1), (0.66, -1)) if k % 2 == 0 else ((0.5, 1),):
                e = unit(V(dx * 0.7, 0.35, s * 0.7))
                self.mushroom(f, lo + (hi - lo) * t + e * 10, e, 21 + self.j(4), stem=False)
        self.solid("hex_logs", o, (300, 170), 0.25)
        o = self.up(pen.c + V(-90, 0, -330))
        f.at(o, -0.5)
        f.tube([V(-110, 26, 0), V(112, 30, 8)], [36, 31], 7, "wood_log", ("wood_end", "wood_end"))
        for x, z, r in ((-58, 14, 26), (-10, -10, 20), (60, 10, 29)):
            self.mushroom(f, V(x, 54, z), V(0.1, 1, z / 40), r)
        self.round_solid("hex_log", o, 120, 6)

    # ---- pond pen: driftwood and rope, jetty ----
    def pond_pen(self):
        pen = self.pens["pond"]
        m = self.mesh("prop_pen_pond_fence")
        pts = self.off_brook(pen.posts(300, corner=60))
        nor = pen.normals(pts)
        c = pen.c
        # the dent of the kidney is the side visitors watch from: posts are shorter there
        rad = [np.linalg.norm(p - c) for p in pts]
        low = [min(1.0, max(0.0, (r - 400) / 130)) for r in rad]
        tops = []
        for k, (p, n) in enumerate(zip(pts, nor)):
            if k in (0, len(pts) - 1):
                tops.append((self.up(p, 100), self.up(p, 52)))
                continue
            b = self.up(p, -16)
            top = b + n * self.j(14) + V(self.j(12), 78 + (64 + self.j(16)) * low[k], self.j(12))
            knee = b + (top - b) * 0.55 + V(self.j(11), 0, self.j(11))
            m.tube([b, knee, top], [18, 14, 9], 4, "driftwood", (None, "wood_end"), roll=self.r.random())
            if k % 3 == 1 and low[k] > 0.5:  # a broken branch
                a = self.r.random() * math.tau
                m.tube([knee - V(0, 6, 0), knee + V(math.cos(a) * 34, 42, math.sin(a) * 34)], [9, 3], 3, "driftwood")
            tops.append((knee + (top - knee) * 0.7, b + (knee - b) * 0.85))
        for k in range(len(pts) - 1):
            (a, a2), (b, b2) = tops[k], tops[k + 1]
            out = unit(nor[k] + nor[k + 1])
            sag = V(0, -20 - 5 * self.r.random(), 0)
            m.tube([a, (a + b) / 2 + sag, b], 7.5, 3, "rope", tile=64)
            if low[k] + low[k + 1] > 1:
                if k % 3 == 0:  # a crooked pole tied across instead of a second rope
                    d = unit(b2 - a2)
                    m.tube([a2 - d * 26 + out * 10 + V(0, self.j(10), 0), b2 + d * 24 + out * 10 + V(0, self.j(12), 0)], [12, 8], 4, "driftwood", ("wood_end", "wood_end"))
                else:
                    m.tube([a2, (a2 + b2) / 2 + sag * 0.7, b2], 6, 3, "rope", tile=64)
        # gate: two crooked driftwood trunks, the sign hangs on a rope between them
        m.fr = self.gate_frame(pen)
        half = GATE["pond"] / 2
        for s in (-1, 1):
            m.tube([V(s * (half + 6), -16, 0), V(s * (half + 24), 120, 6 * s), V(s * (half + 2), 236, 0), V(s * (half - 16), 296 + 14 * s, -8 * s)], [24, 20, 15, 7], 5,
                   "driftwood", (None, "wood_end"))
            m.tube([V(s * (half + 20), 150, 0), V(s * (half + 62), 214, 12)], [11, 4], 3, "driftwood")
        m.tube([V(-half - 2, 262, 0), V(0, 246, 0), V(half + 2, 262, 0)], 9, 4, "rope", tile=64)
        self.sign(m, "pond", (0, 176, 0), ropes=20, lean=4)
        g = self.gate_mesh(pen)
        w = half - 14
        for k in range(6):
            x = -w + 8 + k * (2 * w - 16) / 5
            g.tube([V(x + self.j(6), 6, 0), V(x + self.j(8), 92 + 22 * self.r.random(), 0)], [10, 8], 4, "driftwood", (None, "wood_end"), roll=self.r.random())
        for y, d in ((34, 6), (80, -5)):
            g.tube([V(-w - 4, y, 9), V(w + 4, y + d, 9)], [9, 8], 4, "wood_log", ("wood_end", "wood_end"), tint=DARK)
        self.fence_wall(pen, 300, 22)
        # jetty in the dent, half on the bank, half over the water
        k = min(range(len(pts)), key=lambda i: rad[i])
        o, n = pts[k], unit(pts[k] - c)
        bank = o + n * 130
        f = self.mesh("prop_pen_pond_jetty")
        f.fr = Frame(V(o[0], self.g(bank[0], bank[2]), o[2]), u=V(-n[2], 0, n[0]), w=n)
        for q in range(5):  # thick boards with gaps
            z0, x = -176 + q * 66, self.j(7)
            lo = [V(-76 + x, 8, z0), V(76 + x, 8, z0), V(74 + x, 8, z0 + 58), V(-76 + x, 8, z0 + 58)]
            f.hexa(lo, [p + V(0, 12 + self.j(1.5), 0) for p in lo], "driftwood", turn=True)
        for x in (-62, 62):
            f.tube([V(x, 0, -188), V(x, 0, 156)], 11, 4, "wood_log", ("wood_end", None), tint=DARK)
            f.tube([V(x * 1.2, -90, -168), V(x * 1.25, 74, -172)], [16, 13], 5, "wood_log", (None, "wood_end"))
            f.tube([V(x * 1.2, -40, 110), V(x * 1.25, 52 if x > 0 else 96, 112)], [16, 13], 5, "wood_log", (None, "snow"))
        f.tube([V(77, 62, -170), V(80, 30, -30), V(77, 44, 110)], 7, 3, "rope", tile=64)
        self.bucket(f, V(-38, 20, -130), 0.4)
        self.solid("jetty", o + n * 90, (190, 150), math.atan2(f.fr.m[0][2], f.fr.m[0][0]))

    # ---- terrace pen: palisade of split logs strapped with iron, rock shelter ----
    def terraces_pen(self):
        pen = self.pens["terraces"]
        m = self.mesh("prop_pen_terraces_fence")
        corners = pen.line
        k = 0
        for a, b in zip(corners, corners[1:]):
            L = np.linalg.norm(b - a)
            t = (b - a) / L
            n = V(t[2], 0, -t[0])
            cnt = round((L - 50) / 104)
            w = (L - 50) / cnt
            row = []
            for q in range(cnt):
                x0, x1 = 25 + q * w + 3, 25 + (q + 1) * w - 3
                p0, p1, pm = a + t * x0, a + t * x1, a + t * (x0 + x1) / 2
                y0, y1 = self.g(p0[0], p0[2]), self.g(p1[0], p1[2])
                base, top = min(y0, y1), max(y0, y1)
                h, s = (96, 112, 88, 118, 102, 84, 108)[k % 7] + self.j(4), self.j(9)
                lo = [V(p0[0], base - 14, p0[2]) - n * 9, V(p1[0], base - 14, p1[2]) - n * 9, V(pm[0], base - 14, pm[2]) + n * 24]
                hi = [V(p0[0], top + h + s, p0[2]) - n * 9, V(p1[0], top + h - s, p1[2]) - n * 9, V(pm[0], top + h - 20, pm[2]) + n * 24]
                H = (top + h - base + 14) / 150
                m.face([lo[0], lo[1], hi[1], hi[0]], "wood_planks", [(0, 0), (0.55, 0), (0.55, H), (0, H)], -n)
                na, nb = n * 0.6 - t, n * 0.6 + t
                m.face([lo[0], lo[2], hi[2], hi[0]], "wood_log", [(0, 0), (0.5, 0), (0.5, H), (0, H)], n - t * 0.6, [na, n, n, na])
                m.face([lo[2], lo[1], hi[1], hi[2]], "wood_log", [(0.5, 0), (1, 0), (1, H), (0.5, H)], n + t * 0.6, [n, nb, nb, n])
                m.face(hi, "snow" if k % 6 == 3 else "wood_end", [(0.05, 0.25), (0.95, 0.25), (0.5, 0.95)], V(0, 1, 0) + n * 0.4)
                row.append((x0, x1, top))
                k += 1
            i = 0
            while i < len(row):  # iron straps, one piece per run of stakes on the same level
                j = i
                while j + 1 < len(row) and abs(row[j + 1][2] - row[i][2]) < 3 and j - i < 5:
                    j += 1
                for yy in (28, 62):
                    y = V(0, row[i][2] + yy, 0)
                    for side, off in ((1, 28), (-1, 13)) if yy > 50 else ((1, 28),):
                        p, q = a + t * (row[i][0] + 2) + n * off * side + y, a + t * (row[j][1] - 2) + n * off * side + y
                        m.quad(p, q, q + V(0, 11, 0), p + V(0, 11, 0), "iron", n * side, tile=90)
                i = j + 1
        for p in corners[1:-1]:
            hs = [self.g(p[0] + x, p[2] + z) for x in (-45, 0, 45) for z in (-45, 0, 45)]  # the post may stand on a step
            b, t = V(p[0], min(hs) - 14, p[2]), V(p[0], max(hs) + 152, p[2])
            m.tube([b, t], [36, 32], 6, "wood_log", (None, "snow"))
            m.tube([t - V(0, 46, 0), t - V(0, 26, 0)], 35, 6, "iron", tile=90)
        # gate: two thick squared trunks with iron caps, sign on a bracket
        m.fr = self.gate_frame(pen)
        half = GATE["terraces"] / 2
        for s, h in ((-1, 292), (1, 206)):
            m.box(V(s * (half + 20), -14, 0), (54, h, 54), "wood_log", top=0.86, skip="bt", yaw=0.05 * s)
            m.box(V(s * (half + 20), h - 16, 0), (56, 22, 56), "iron", top=0.5, yaw=0.05 * s, tile=90)
        m.tube([V(-half - 46, 244, 0), V(half * 0.35, 256, 0)], [16, 13], 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        m.tube([V(-half + 4, 176, 0), V(-half + 66, 244, 0)], 9, 4, "wood_log", tint=DARK)
        self.sign(m, "terraces", (-4, 178, 0), ropes=20, lean=-3)
        g = self.gate_mesh(pen)
        w = half - 9
        g.hexa([V(-w, 8, -8), V(w, 8, -8), V(w, 8, 8), V(-w, 8, 8)], [V(-w, 118, -8), V(w, 104, -8), V(w, 104, 8), V(-w, 118, 8)], "driftwood", tile=105, tint=FRESH)
        for s in (-1, 1):
            for y in (24, 74):
                g.quad(V(-w, y, 12 * s), V(w, y, 12 * s), V(w, y + 15, 12 * s), V(-w, y + 15, 12 * s), "iron", V(0, 0, s), tile=90)
            g.box(V(w * 0.62, 46, 12 * s), (26, 24, 10), "iron", top=0.8, tile=90)
        self.fence_wall(pen, 1000, 26)
        # shelter: leaning boulders under a slab, on the highest level
        best = (-1e9, 190, -130)
        for x in range(-300, 420, 30):
            for z in range(-360, 300, 30):
                p = pen.c + V(x, 0, z)
                if self._clear(pen, p, 245) and self._level(p, 190):
                    best = max(best, (self.g(p[0], p[2]) - 0.02 * math.hypot(x - 190, z + 130), x, z))
        o = self.up(pen.c + V(best[1], 0, best[2]))
        f = self.mesh("prop_pen_terraces_shelter")
        d = unit((pen.gate - o) * V(1, 0, 1))
        f.fr = Frame(o, u=V(-d[2], 0, d[0]), w=d)
        for x, s, h in ((-128, 84, 138), (126, 92, 156)):
            f.box(V(x, -14, 4), (s, h, 190), "rock", top=0.74, yaw=0.08 if x > 0 else -0.12, shift=(-x * 0.1, -6))
        f.box(V(0, -14, -92), (230, 148, 60), "rock", top=0.9, yaw=0.03, tint=DARK, skip="bt")
        slab = [V(-206, 120, -132), V(40, 128, -150), V(214, 138, -116), V(190, 142, 112), V(-20, 130, 138), V(-196, 122, 96)]
        top = [p * V(0.86, 1, 0.84) + V(4, h, 0) for p, h in zip(slab, (48, 62, 50, 52, 58, 44))]
        for i in range(6):
            q = (i + 1) % 6
            e = (slab[i] + slab[q]) / 2
            f.quad(slab[i], slab[q], top[q], top[i], "rock", V(e[0], 30, e[2]))
            f.face([top[i], top[q], V(0, 196, 0)], "snow" if i in (0, 1, 5) else "rock", [(0, 0), (1, 0), (0.5, 0.8)], V(0, 1, 0))
        f.face(slab, "rock", [(p[0] / 150, p[2] / 150) for p in slab], V(0, -1, 0), tint=DARK)
        f.box(V(6, -6, -6), (150, 26, 120), "straw", top=0.7)
        f.box(V(238, -10, 70), (70, 52, 62), "rock", top=0.62, yaw=0.5)
        self.solid("terraces_shelter", o, (400, 250), math.atan2(f.fr.m[0][2], f.fr.m[0][0]))

    def _clear(self, pen, p, d):
        for a, b in zip(pen.line, pen.line[1:] + pen.line[:1]):
            t = min(1, max(0, (p - a) @ (b - a) / ((b - a) @ (b - a))))
            if np.linalg.norm(a + (b - a) * t - p) < d:
                return False
        return True

    def _level(self, p, r):
        h = self.g(p[0], p[2])
        return all(abs(self.g(p[0] + r * math.cos(a), p[2] + r * math.sin(a)) - h) < 4 for a in (math.tau * k / 10 for k in range(10)))

    # ---- long pen: log rails, open stable ----
    def long_pen(self):
        pen = self.pens["long"]
        m = self.mesh("prop_pen_long_fence")
        pts = pen.posts(400, corner=45)
        nor = pen.normals(pts)
        for k, p in enumerate(pts):
            if k in (0, len(pts) - 1):
                continue
            b = self.up(p, -14)
            m.tube([b, b + V(self.j(8), 142 + self.j(8), self.j(8))], [25, 22], 5, "wood_log", (None, "snow" if k % 3 == 0 else "wood_end"), roll=self.r.random())
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            t = unit(b - a)
            for y, r in ((44, 15), (94, 17)):
                side = 1 if (k + (y > 50)) % 2 else -1  # rails pass the posts alternately on either face
                e0, e1 = (0 if k == 0 else 34), (0 if k == len(pts) - 2 else 34)
                a2 = self.up(a - t * e0, y + self.j(7)) + nor[k] * side * 24
                b2 = self.up(b + t * e1, y + self.j(7)) + nor[k + 1] * side * 24
                if self.r.random() < 0.5:
                    a2, b2 = b2, a2
                m.tube([a2, b2], [r, r * 0.78], 4 if y < 50 else 5, "wood_log", ("wood_end", "wood_end"), roll=self.r.random(), tint=(1, 0.93, 0.86))
        # gate: tall log portal, three-bar gate with a brace
        m.fr = self.gate_frame(pen)
        half = GATE["long"] / 2
        for s in (-1, 1):
            m.tube([V(s * (half + 24), -16, 0), V(s * (half + 18), 300 + 8 * s, 0)], [27, 22], 6, "wood_log", (None, "wood_end"))
            m.tube([V(s * (half + 20), 196, 0), V(s * (half - 50), 268, 0)], 11, 4, "wood_log", tint=DARK)
        m.tube([V(-half - 92, 266, 0), V(0, 282, 0), V(half + 84, 272, 0)], [22, 20, 18], 6, "wood_log", ("wood_end", "wood_end"))
        self.sign(m, "long", (0, 192, 0), ropes=26, lean=3)
        g = self.gate_mesh(pen)
        w = half - 8
        for y, r in ((22, 12), (60, 11), (100, 13)):
            g.tube([V(-w, y + 2, 0), V(w, y - 3, 0)], [r, r * 0.85], 5, "wood_log", ("wood_end", "wood_end"), tint=(1, 0.93, 0.86))
        for x in (-w + 16, w - 16):
            g.box(V(x, 4, 0), (24, 116, 34), "wood_planks", top=0.95)
        g.hexa([V(-w + 30, 14, 12), V(-w + 54, 14, 12), V(-w + 54, 14, 19), V(-w + 30, 14, 19)], [V(w - 54, 108, 12), V(w - 30, 108, 12), V(w - 30, 108, 19), V(w - 54, 108, 19)],
               "driftwood", skip="bt0", tint=FRESH)
        self.fence_wall(pen, 400, 32)
        # open stable with three stalls at the back
        f = self.mesh("prop_pen_long_stable")
        d = unit(pen.gate - pen.c)
        o = pen.c - d * (self.data["long"]["extent"][1] / 2 - 170)
        u = V(-d[2], 0, d[0])
        f.fr = Frame(self.up(o), u=u, w=d)
        W, zb, zf = 300, -104, 104
        for k in range(4):
            x = -W + k * 200 + (6 if k == 1 else 0)
            f.tube([V(x, -14, zf), V(x + self.j(6), 196, zf)], [19, 16], 5, "wood_log")
            if k % 3:
                f.hexa([V(x - 6, 0, zb), V(x + 6, 0, zb), V(x + 6, 0, 50), V(x - 6, 0, 50)], [V(x - 6, 104, zb), V(x + 6, 104, zb), V(x + 6, 88, 50), V(x - 6, 88, 50)],
                       "wood_planks", skip="b0")
        f.hexa([V(-W, -6, zb - 6), V(W, -6, zb - 6), V(W, -6, zb + 6), V(-W, -6, zb + 6)], [V(-W, 190, zb - 6), V(W, 190, zb - 6), V(W, 190, zb + 6), V(-W, 190, zb + 6)],
               "wood_planks", skip="bt13")
        for s in (-1, 1):  # side walls with their gable
            for q in (-1, 1):
                x = s * W + q * 6
                f.face([V(x, -6, zb), V(x, -6, zf), V(x, 190, zf), V(x, 272, 0), V(x, 190, zb)], "wood_planks", [(0, 0), (1.4, 0), (1.4, 1.3), (0.7, 1.85), (0, 1.3)], V(q, 0, 0))
        x0, x1 = -W - 44, W + 44
        drop = V(0, 15, 0)
        for s in (-1, 1):  # two roof slopes, the ridge sags in the middle
            e = s * 158
            lo = [V(x0, 172, e), V(0, 164, e * 1.02), V(x1, 174, e)]
            hi = [V(x0, 290, 0), V(0, 276, 0), V(x1, 288, 0)]
            for i in range(2):
                f.quad(lo[i], lo[i + 1], hi[i + 1], hi[i], "roof_wood", V(0, 1, s), tile=170)
                f.quad(lo[i] - drop, lo[i + 1] - drop, lo[i + 1], lo[i], "wood_planks", V(0, 0, s), turn=True, tint=DARK)
            f.quad(lo[0] - drop, lo[2] - drop, hi[2] - drop, hi[0] - drop, "roof_wood", V(0, -1, -0.2 * s), tint=DARKER)
            for x, a, b in ((-1, lo[0], hi[0]), (1, lo[2], hi[2])):
                f.quad(a - drop, b - drop, b, a, "wood_planks", V(x, 0, 0), turn=True, tint=DARK)
        left = V(x0, 172, 158), V(0, 164, 161), V(0, 276, 0), V(x0, 290, 0)
        right = V(0, 164, 161), V(x1, 174, 158), V(x1, 288, 0), V(0, 276, 0)
        self.snow(f, left, [(0.01, 0.4), (0.42, 0.7), (0.72, 0.62), (0.84, 0.97), (0.01, 0.97)], V(0, 1, 1))
        self.snow(f, right, [(0.35, 0.97), (0.68, 0.6), (0.99, 0.28), (0.99, 0.97)], V(0, 1, 1))
        f.tube([V(x0 - 14, 292, 0), V(0, 279, 0), V(x1 + 14, 291, 0)], 13, 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        f.box(V(-196, 0, -46), (170, 44, 78), "straw", top=0.66)
        f.box(V(200, 0, -62), (170, 58, 52), {"*": "wood_planks", "t": "hay"}, top=1.12)
        self.solid("long_stable", o - d * 30, (650, 310), math.atan2(u[2], u[0]))

    # ---- aviary: eight bent ribs, netting, perches ----
    def aviary(self):
        pen = self.pens["aviary"]
        H = self.data["aviary"]["height"]
        R = self.data["aviary"]["radius"] / math.cos(math.pi / 8)
        c = self.up(pen.c)
        m = self.mesh("prop_pen_aviary_cage")
        m.at(c)
        prof = [(R, -14), (R * 1.05, H * 0.32), (R * 0.96, H * 0.60), (R * 0.62, H * 0.85), (26, H * 0.985)]
        rib = [[V(r * math.cos(a), y, r * math.sin(a)) for r, y in prof] for a in (math.radians(22.5 + 45 * k) for k in range(8))]
        for r in rib:
            m.tube(r, [22, 18, 16, 13, 9], 3, "wood_log")
        for k in range(8):
            a, b = rib[k], rib[(k + 1) % 8]
            n = unit((a[1] + b[1]) * V(1, 0, 1))
            door = k == 7  # the side facing the gate
            lo = [a[0] * V(1, 0, 1), b[0] * V(1, 0, 1)]
            for i in range(4):
                if door and i == 0:
                    continue
                p = [lo[0] if i == 0 else a[i], lo[1] if i == 0 else b[i], b[i + 1], a[i + 1]]
                w0, w1, h = (np.linalg.norm(q) / 82 for q in (p[1] - p[0], p[2] - p[3], p[3] - p[0]))
                t = [(-w0 / 2, 0), (w0 / 2, 0), (w1 / 2, h), (-w1 / 2, h)]
                m.sheet(p, "net_a", t, n + V(0, 0.1, 0))
            for i, r in ((1, 10), (2, 9)):
                m.tube([a[i], b[i]], r, 3, "rope" if i != 1 else "wood_log", tile=64 if i != 1 else 150)
            if not door:  # kick board
                i0, i1, o0, o1 = lo[0] * 0.965, lo[1] * 0.965, lo[0] * 1.02, lo[1] * 1.02
                y, d = V(0, 46 + self.j(5), 0), V(0, 10, 0)
                m.quad(o0 - d, o1 - d, o1 + y, o0 + y, "wood_planks", n, turn=True)
                m.quad(i0 - d, i1 - d, i1 + y, i0 + y, "wood_planks", -n, turn=True)
                m.quad(o0 + y, o1 + y, i1 + y, i0 + y, "wood_planks", V(0, 1, 0), turn=True)
        top = V(0, H * 0.985, 0)
        m.cone(top - V(0, 12, 0), 54, 44, 6, "thatch", rim=10, tile=100, under="thatch")
        m.tube([top + V(0, 22, 0), top + V(4, 76, 2)], [8, 5], 4, "wood_log")
        for s in (-1, 1):  # a carved wooden bird on the top: two wings
            wing = [top + V(4, 76, 2), top + V(4 + 46 * s, 94, 30 * s), top + V(4 + 40 * s, 78, -6 * s)]
            m.sheet(wing, "wood_planks", [(0, 0), (0.5, 0.2), (0.4, 0)], V(0, 1, 0))
        # door frame, sign above it, netted door
        m.fr = self.gate_frame(pen)
        half = GATE["aviary"] / 2
        side = math.dist(rib[7][0], rib[0][0]) / 2
        for s in (-1, 1):
            m.tube([V(s * (half + 9), -12, 4), V(s * (half + 9), H * 0.32, 10)], [13, 12], 4, "wood_log", roll=math.pi / 4)
            x0, x1 = sorted((s * (half + 9), s * side))
            m.quad(V(x0, 0, 2), V(x1, 0, 2), V(x1, H * 0.32, 14), V(x0, H * 0.32, 14), "wicker", V(0, 0, 1), both=True, tile=110)
        m.tube([V(-side - 14, H * 0.335, 20), V(side + 14, H * 0.335, 20)], 13, 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        self.sign(m, "aviary", (0, H * 0.335 + 68, 34), 120, 106, lean=3)
        g = self.gate_mesh(pen)
        w, h = half - 6, H * 0.32 - 18
        for s in (-1, 1):
            g.tube([V(s * w, 8, 8), V(s * w, h, 12)], 9, 4, "wood_log", roll=math.pi / 4, tint=DARK)
        for y in (h * 0.5, h - 2):
            g.tube([V(-w, y, 10), V(w, y, 10)], 8, 4, "wood_log", roll=math.pi / 4, tint=DARK)
        g.quad(V(-w, h * 0.5, 10), V(w, h * 0.5, 10), V(w, h, 12), V(-w, h, 12), "net_a", V(0, 0, 1), tile=82, both=True)
        g.quad(V(-w, 8, 8), V(w, 8, 8), V(w, h * 0.5, 10), V(-w, h * 0.5, 10), "wood_planks", V(0, 0, 1), tile=110, both=True)
        self.fence_wall(pen, 1000, 24)
        # dead tree, perches and nest box
        f = self.mesh("prop_pen_aviary_perches")
        f.at(c, 0.35)
        f.tube([V(-30, -10, 0), V(-22, 170, 14), V(12, 318, 0), V(2, 430, 18)], [30, 23, 16, 7], 5, "driftwood")
        for p, q, r in ((V(-22, 176, 12), V(-166, 262, 76), 12), (V(-6, 236, 8), V(132, 306, -84), 12), (V(10, 306, 2), V(-58, 408, -104), 9)):
            f.tube([p, (p + q) / 2 + V(0, -12, 0), q], [r, r * 0.8, r * 0.5], 4, "driftwood", (None, "wood_end"))
        f.tube([V(-326, 168, -116), V(330, 176, -112)], 11, 4, "wood_log")
        f.box(V(150, 176, -112), (84, 74, 72), "wood_planks", skip="", yaw=0.1)
        f.cone(V(150, 250, -112), 72, 46, 4, "roof_wood", roll=math.pi / 4 + 0.1, tile=110)
        f.face([V(150 + 18 * math.cos(t), 212 + 18 * math.sin(t), -74) for t in (math.tau * k / 6 for k in range(6))], "iron", [(0.5, 0.5)] * 6, V(0, 0, 1), tint=(0.3, 0.3, 0.3))
        self.round_solid("aviary_tree", c, 60, 6)
