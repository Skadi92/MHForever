# Entrance arch, and the plaza's well, feed shed, notice board, item box and dressing.
# SPDX-License-Identifier: GPL-3.0-or-later
import math

import numpy as np

from ranch_base import DARK, DARKER, Base
from ranch_mesh import Frame, V, unit


class Plaza(Base):
    def build_plaza(self):
        self.centre = V(*self.layout["plaza"]["center"])
        self.entrance()
        self.well()
        self.shed()
        self.board()
        self.item_box()
        self.dressing()

    def facing(self, o, target):
        """Frame at o whose z axis looks at target."""
        d = unit((target - o) * V(1, 0, 1))
        f = Frame(self.up(o), u=V(d[2], 0, -d[0]), w=d)
        return f, math.atan2(f.m[0][2], f.m[0][0])

    # ---- entrance ----
    def entrance(self):
        p = V(*self.layout["entrance"]["pos"])
        m = self.mesh("prop_entrance_arch")
        m.at(self.up(p))  # +z = outside, toward the cliff gap
        half = 330  # the legs stand outside the lane one walks in
        for s in (-1, 1):
            m.tube([V(s * (half + 16), -20, 0), V(s * (half + 10), 66, 0)], [74, 56], 6, "stonewall", (None, "snow"), around=3)
            m.tube([V(s * (half + 10), 44, 0), V(s * (half - 4), 300, 0), V(s * (half - 30), 560 + 6 * s, 0)], [40, 35, 29], 6, "wood_log")
            m.tube([V(s * (half + 112), -16, 0), V(s * (half - 6), 280, 0)], [24, 18], 5, "wood_log", tint=DARK)
            m.tube([V(s * (half + 3), 170, 0), V(s * (half + 1), 198, 0)], [42, 41], 6, "rope", tile=64, around=3)
            m.tube([V(s * (half - 14), 396, 0), V(s * (half - 104), 412, 0)], [11, 8], 4, "wood_log", (None, "wood_end"))
            self.lantern(m, V(s * (half - 88), 406, 0))
        # everything over the lane stays above 350: the camera passes at 315
        m.tube([V(-half - 130, 484, 0), V(-half * 0.5, 512, 0), V(half * 0.5, 510, 0), V(half + 134, 478, 0)], [25, 31, 31, 23], 6, "wood_log", ("wood_end", "wood_end"))
        xs, hs = [-half - 170, -half * 0.55, half * 0.55, half + 176], [614, 584, 582, 622]  # shingle roof, higher at both ends
        t = V(0, 14, 0)
        for s in (-1, 1):
            for i in range(3):
                a, b = V(xs[i], hs[i], 0), V(xs[i + 1], hs[i + 1], 0)
                lo0, lo1 = a + V(8 if i == 0 else 0, -62, 96 * s), b + V(-8 if i == 2 else 0, -62, 96 * s)
                m.quad(lo0, lo1, b, a, "roof_wood", V(0, 1, s), tile=130)
                m.quad(lo0 - t, lo1 - t, lo1, lo0, "wood_planks", V(0, 0, s), turn=True, tint=DARK)
                m.quad(lo0 - t, lo1 - t, b - t, a - t, "roof_wood", V(0, -1, 0), tint=DARKER)
                if s > 0:
                    self.snow(m, (lo0, lo1, b, a), ((0.0, 0.8), (0.1, 0.95), (1, 0.15))[i])
            for x, a in ((-1, V(xs[0], hs[0], 0)), (1, V(xs[3], hs[3], 0))):
                lo = a + V(-8 * x, -62, 96 * s)
                m.quad(lo - t, a - t, a, lo, "wood_planks", V(x, 0, 0), turn=True, tint=DARK)
        m.tube([V(x + (-16 if i == 0 else 16 if i == 3 else 0), h + 4, 0) for i, (x, h) in enumerate(zip(xs, hs))], [15, 13, 13, 15], 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        self.sign(m, "arch", (0, 404, 0), 300, 98, ropes=34, lean=3)
        for s in (-1, 1):
            self.round_solid("arch", p + V(s * (half + 30), 0, 0), 84, 6)

    # ---- small props ----
    def lantern(self, m, top):
        m.tube([top, top - V(0, 24, 0)], 3, 3, "rope", tile=64)
        m.cone(top - V(0, 40, 0), 30, 20, 4, "iron", roll=math.pi / 4, tile=80)
        m.box(top - V(0, 84, 0), (30, 44, 30), "lamp", top=1.1, tint=(1.5, 1.35, 0.95), skip="t")

    def barrel(self, m, c, h=92, r=34, top="wood_end"):
        c = np.asarray(c, float)
        m.tube([c - V(0, 6, 0), c + V(0, h * 0.5, 0), c + V(0, h, 0)], [r * 0.84, r, r * 0.84], 6, "wood_planks", (None, top), around=2)
        if h > 90:
            m.tube([c + V(0, h * 0.66, 0), c + V(0, h * 0.78, 0)], [r, r * 0.97], 6, "iron", tile=90)

    def sack(self, m, c, yaw, s=1.0):
        c = np.asarray(c, float)
        lean = V(math.cos(yaw), 0, math.sin(yaw)) * 7
        m.tube([c - V(0, 4, 0), c + V(0, 52 * s, 0) + lean, c + V(0, 70 * s, 0) + lean * 1.4], [33 * s, 15 * s, 19 * s], 5, "sack",
               (None, "sack"), roll=yaw, tile=90, tint=(1, 0.95, 0.85))

    def bale(self, m, c, yaw, size=(104, 56, 62)):
        m.box(c, size, "hay", yaw=yaw, top=0.94, tile=100)
        fr = m.fr
        co, si = math.cos(yaw), math.sin(yaw)
        m.fr = Frame(fr.p(c), u=fr.d(V(co, 0, si)), w=fr.d(V(-si, 0, co)))
        z, y = size[2] / 2 + 3, size[1] + 3
        for x in (0,) if c[1] > 0 else ():  # string, on the top bale only
            for s in (-1, 1):
                m.quad(V(x - 4, 0, z * s), V(x + 4, 0, z * s), V(x + 4, y, z * 0.95 * s), V(x - 4, y, z * 0.95 * s), "rope", V(0, 0, s), tile=64)
            m.quad(V(x - 4, y, z * 0.95), V(x + 4, y, z * 0.95), V(x + 4, y, -z * 0.95), V(x - 4, y, -z * 0.95), "rope", V(0, 1, 0), tile=64)
        m.fr = fr

    def pot(self, m, c):
        m.tube([c, c + V(0, 32, 0)], [11, 15], 4, "iron", (None, "iron"), tint=(1.5, 1.05, 0.8), tile=90)

    # ---- plaza buildings ----
    def well(self):
        m = self.mesh("prop_plaza_well")
        o = self.centre + V(-10, 0, -40)
        m.at(self.up(o), 0.25)
        n = 8

        def ring(r, y):
            return [V(r * math.cos(math.tau * k / n), y, r * math.sin(math.tau * k / n)) for k in range(n + 1)]

        ob, ot, it, ib = ring(102, -10), ring(92, 70), ring(62, 70), ring(62, 26)
        for k in range(n):
            e = (ob[k] + ob[k + 1]) * V(1, 0, 1)
            m.quad(ob[k], ob[k + 1], ot[k + 1], ot[k], "stonewall", e, uv=(k * 0.5, 0, k * 0.5 + 0.5, 0.6))
            m.quad(ot[k], ot[k + 1], it[k + 1], it[k], "snow" if k in (5, 6) else "rock", V(0, 1, 0))
            m.quad(ib[k], ib[k + 1], it[k + 1], it[k], "stonewall", -e, uv=(k * 0.5, 0, k * 0.5 + 0.5, 0.3), tint=DARKER)
        m.face(ib[:n], "iron", [(0.5, 0.5)] * n, V(0, 1, 0), tint=(0.55, 0.8, 1.0))
        for s in (-1, 1):
            m.tube([V(s * 84, 40, 0), V(s * 78, 200, 0)], [15, 13], 5, "wood_log")
        m.tube([V(-112, 110, 0), V(108, 113, 0)], 13, 5, "wood_log", ("wood_end", "wood_end"), tint=DARK)
        m.tube([V(-20, 111, 0), V(24, 112, 0)], 18, 5, "rope", ("rope", "rope"), tile=64)
        m.tube([V(6, 102, 14), V(6, 80, 16)], 4, 3, "rope", tile=64)
        self.bucket(m, V(6, 46, 16))
        t = V(0, 13, 0)
        for s in (-1, 1):
            a, b, t0, t1 = V(-124, 168, 70 * s), V(122, 174, 70 * s), V(-118, 222, 0), V(116, 217, 0)
            m.quad(a, b, t1, t0, "thatch", V(0, 1, s), tile=120)
            m.quad(a - t, b - t, b, a, "thatch", V(0, 0, s), tile=120)
            m.quad(a - t, b - t, t1 - t, t0 - t, "thatch", V(0, -1, 0), tint=DARKER, tile=120)
            for x, p, q in ((-1, a, t0), (1, b, t1)):
                m.quad(p - t, q - t, q, p, "thatch", V(x, 0, 0), tile=120)
        m.tube([V(-132, 224, 0), V(128, 219, 0)], 10, 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        self.round_solid("well", o, 106, 8)
        # stone trough fed from the well; it fills the place where the roof would hide somebody
        q = self.centre + V(-5, 0, -262)
        m.at(self.up(q), 0.06)
        m.box(V(0, -6, 0), (196, 50, 72), "stonewall", top=0.94, skip="bt", tile=130)
        for s in (-1, 1):
            m.quad(V(-92, 44, 34 * s), V(92, 44, 34 * s), V(84, 44, 22 * s), V(-84, 44, 22 * s), "rock", V(0, 1, 0), tile=120)
            m.quad(V(92 * s, 44, -34), V(92 * s, 44, 34), V(84 * s, 44, 22), V(84 * s, 44, -22), "rock", V(0, 1, 0), tile=120)
        m.quad(V(-84, 36, -22), V(84, 36, -22), V(84, 36, 22), V(-84, 36, 22), "water_t", V(0, 1, 0), tile=130, tint=(0.8, 0.95, 1.0))
        self.solid("trough", q, (210, 150), 0.06)

    def shed(self):
        """Feed shed, open toward the middle of the plaza."""
        m = self.mesh("prop_plaza_shed")
        o = self.centre + V(-440, 0, -300)
        m.fr, yaw = self.facing(o, self.centre + V(0, 0, 60))
        W, D = 180, 110
        pale = (0.95, 0.9, 0.86)
        for s in (-1, 1):
            m.tube([V(s * W, -14, D), V(s * W - 4, 234, D + 6)], [20, 17], 5, "wood_log")
            m.hexa([V(s * W - 6, -6, -D), V(s * W + 6, -6, -D), V(s * W + 6, -6, D), V(s * W - 6, -6, D)],
                   [V(s * W - 6, 172, -D), V(s * W + 6, 172, -D), V(s * W + 6, 218, D), V(s * W - 6, 218, D)], "wood_planks", skip="bt02", tint=pale)
        m.hexa([V(-W, -6, -D - 6), V(W, -6, -D - 6), V(W, -6, -D + 6), V(-W, -6, -D + 6)], [V(-W, 172, -D - 6), V(W, 172, -D - 6), V(W, 174, -D + 6), V(-W, 174, -D + 6)],
               "wood_planks", skip="bt13", tint=pale)
        lo = [V(-W - 46, 156, -D - 44), V(W + 40, 160, -D - 44), V(W + 48, 234, D + 62), V(-W - 40, 218, D + 62)]
        m.hexa(lo, [p + V(0, 18, 0) for p in lo], {"*": "wood_planks", "t": "roof_wood", "b": "roof_wood"}, skip="", tile=170)
        self.snow(m, [p + V(0, 18, 0) for p in lo], (0.05, 0.95))
        m.tube([V(-W - 10, 200, D + 20), V(W + 14, 209, D + 20)], 14, 4, "wood_log", ("wood_end", "wood_end"), roll=math.pi / 4)
        m.box(V(-78, 0, -52), (160, 62, 92), {"*": "wood_planks", "t": "hay"}, top=1.08, tint=(1, 0.95, 0.9))  # feed trough
        m.cone(V(-78, 60, -52), 46, 44, 6, "hay", tint=(1.5, 1.4, 1.2))
        self.sack(m, V(64, 0, -54), 0.5, 1.15)
        self.sack(m, V(128, 0, -40), 2.2, 1.0)
        self.sack(m, V(96, 0, 14), 4.0, 0.95)
        m.box(V(0, 128, -D + 24), (340, 9, 40), "wood_planks", skip="0", turn=True)
        for x in (-110, 60):
            self.pot(m, V(x, 137, -D + 24))
        # the side seen from the round pen: frame, crossed braces, a shutter, firewood stacked under the eave
        x = -W - 13
        for z0, y0, z1, y1 in ((-D + 4, 20, D - 4, 20), (-D + 4, 158, D - 4, 200), (-D + 10, 24, 0, 170), (D - 10, 24, 0, 170)):
            k = V(0, 9, 0)
            m.quad(V(x, y0 - 9, z0), V(x, y1 - 9, z1), V(x, y1 + 9, z1), V(x, y0 + 9, z0), "driftwood", V(-1, 0, 0), turn=True, tint=(0.9, 0.78, 0.62))
        for z in (-D, D - 14):
            m.box(V(x + 2, -6, z), (18, 176 if z < 0 else 218, 20), "wood_log", skip="b")
        for q, (z, y) in enumerate(((-78, 16), (-46, 17), (-14, 16), (18, 17), (50, 15), (-62, 45), (-30, 46), (2, 45), (-46, 74), (-14, 75))):
            m.tube([V(x - 64 - self.r.uniform(0, 12), y, z), V(x - 4, y, z)], 15 + self.j(2), 5, "wood_log", ("wood_end", None), roll=q)
        for z, rake in ((-40, False), (22, True)):  # tools leaning on the outer wall
            a = V(W + 14, 166, z + 8)
            m.tube([V(W + 56, 0, z), a], 5, 3, "wood_log")
            if rake:
                m.box(a, (10, 10, 58), "wood_planks", skip="")
                for q in (-20, 0, 20):
                    m.tube([a + V(0, 8, q), a + V(8, 34, q)], 4, 3, "iron", tile=90)
            else:
                m.box(a - V(0, 4, 0), (8, 48, 36), "iron", skip="", top=0.7, tile=90)
        self.solid("shed", o, (450, 250), yaw)

    def board(self):
        m = self.mesh("prop_plaza_board")
        o = self.centre + V(400, 0, -330)
        m.fr, yaw = self.facing(o, self.centre)
        m.fr.m[1] = m.fr.m[1] * 0.80  # its top under 190: a head behind it still shows
        for s in (-1, 1):
            m.tube([V(s * 92, -14, 0), V(s * 88 + 3, 214 + 6 * s, 0)], [15, 13], 5, "wood_log")
        m.hexa([V(-82, 70, -7), V(82, 66, -7), V(82, 66, 7), V(-82, 70, 7)], [V(-82, 182, -7), V(82, 178, -7), V(82, 178, 7), V(-82, 182, 7)], "wood_planks", skip="13", turn=True)
        for x, y, w, h, a in ((-50, 124, 40, 52, 0.06), (2, 146, 44, 36, -0.08), (50, 112, 36, 48, 0.1), (2, 94, 40, 34, 0.02)):
            co, si = math.cos(a) / 2, math.sin(a) / 2
            m.face([V(x + p * w * co - q * h * si, y + p * w * si + q * h * co, 11) for p, q in ((-1, -1), (1, -1), (1, 1), (-1, 1))], "paper", [(0, 0), (1, 0), (1, 1), (0, 1)], V(0, 0, 1))
        for s in (-1, 1):
            a, b, t0, t1 = V(-126, 194, 44 * s), V(128, 200, 44 * s), V(-124, 236, 0), V(124, 230, 0)
            m.quad(a, b, t1, t0, "snow" if s < 0 else "roof_wood", V(0, 1, s), tile=130)
            m.quad(a - V(0, 8, 0), b - V(0, 8, 0), b, a, "wood_planks", V(0, 0, s), turn=True, tint=DARK)
            m.quad(a - V(0, 8, 0), b - V(0, 8, 0), t1 - V(0, 8, 0), t0 - V(0, 8, 0), "roof_wood", V(0, -1, 0), tint=DARKER)
        self.solid("board", o, (210, 44), yaw)

    def item_box(self):
        """A low chest shaped like half a barrel, with curved antler handles, on a stone slab."""
        m = self.mesh("prop_item_box")
        o = V(*self.layout["item_box"]["pos"])
        m.fr, yaw = self.facing(o, self.centre + V(0, 0, 520))
        m.box(V(0, -8, 0), (208, 20, 134), "rock", top=0.95)
        m.box(V(0, 12, 0), (180, 56, 104), "wood_planks", top=1.06, skip="bt", turn=True, tint=(0.95, 0.72, 0.6))
        arc = [(58 * math.cos(t), 68 + 46 * math.sin(t)) for t in (math.pi * k / 5 for k in range(6))]
        for (z0, y0), (z1, y1) in zip(arc, arc[1:]):
            e = V(0, (y0 + y1) / 2 - 62, (z0 + z1) / 2)
            nn = [V(0, y0 - 64, z0), V(0, y0 - 64, z0), V(0, y1 - 64, z1), V(0, y1 - 64, z1)]
            m.face([V(-98, y0, z0), V(98, y0, z0), V(98, y1, z1), V(-98, y1, z1)], "wood_planks", [(0, 0), (0, 1.3), (0.24, 1.3), (0.24, 0)], e, nn, tint=(1.0, 0.76, 0.62))
            for x in (-70, 70):  # iron hoops over the lid
                k = 1.07
                m.face([V(x + sx, 66 + (y - 66) * k, z * k) for sx, y, z in ((-9, y0, z0), (9, y0, z0), (9, y1, z1), (-9, y1, z1))], "iron", [(0, 0), (0.25, 0), (0.25, 0.4), (0, 0.4)], e, nn)
        for s in (-1, 1):
            m.face([V(s * 98, y, z) for z, y in arc], "wood_end", [(0.5 + z / 125, (y - 66) / 50) for z, y in arc], V(s, 0, 0), tint=(1, 0.85, 0.75))
            m.tube([V(s * 88, 52, 0), V(s * 128, 64, 10), V(s * 142, 104, -4)], [13, 10, 3], 4, "antler", tile=100)
            m.quad(V(s * 70 - 9, 12, 54), V(s * 70 + 9, 12, 54), V(s * 70 + 9, 70, 58.5), V(s * 70 - 9, 70, 58.5), "iron", V(0, 0, 1), tile=90)
        m.tube([V(0, 62, 52), V(0, 62, 65)], [22, 19], 6, "iron", (None, "gold"), tile=90)
        self.solid("item_box", o, self.layout["item_box"]["walls"], yaw)

    def dressing(self):
        m = self.mesh("prop_plaza_dressing")
        pc = self.centre
        # cart loaded with hay
        o, yaw = pc + V(-470, 0, 385), -0.35
        m.at(self.up(o), yaw)
        m.hexa([V(-96, 58, -56), V(96, 50, -56), V(96, 50, 56), V(-96, 58, 56)], [V(-108, 104, -66), V(104, 96, -66), V(104, 96, 66), V(-108, 104, 66)], {"*": "wood_planks", "t": "hay"},
               skip="", turn=True)
        m.cone(V(-4, 99, 0), 64, 50, 6, "hay", tip=(-10, 4))
        for s in (-1, 1):
            m.tube([V(-10, 46, 66 * s), V(-10, 46, 80 * s)], 48, 8, "wood_planks", ("wood_end", "wood_end"), roll=0.2)
            m.tube([V(-10, 46, 79 * s), V(-10, 46, 89 * s)], [12, 10], 4, "iron", (None, "iron"), tile=90)
            m.tube([V(70, 54, 46 * s), V(222, 8, 38 * s)], [9, 7], 4, "wood_log", (None, "wood_end"))
        m.tube([V(200, 15, -48), V(200, 15, 48)], 7, 4, "wood_log", ("wood_end", "wood_end"))
        self.solid("cart", o + Frame(yaw=yaw).d(V(50, 0, 0)), (330, 180), yaw)
        # hay bales beside the shed
        o = pc + V(-650, 0, -130)
        m.at(self.up(o), 0.5)
        self.bale(m, V(0, -3, 0), 0.1)
        self.bale(m, V(8, -3, 70), -0.08)
        self.bale(m, V(6, 53, 34), 0.35, (100, 54, 60))
        self.solid("bales", o + Frame(yaw=0.5).d(V(0, 0, 35)), (130, 150), 0.5)
        # haystacks behind the shed, where nobody could be seen
        for x, z, s in ((9480, 10085, 1.0), (9700, 9990, 0.92)):
            o = V(x, 0, z)
            m.at(self.up(o), x * 0.01)
            m.tube([V(0, -6, 0), V(0, 48 * s, 0)], [104 * s, 112 * s], 8, "hay", tile=110, around=4)
            m.cone(V(0, 47 * s, 0), 114 * s, 84 * s, 8, "hay", tip=(8, 6), tile=110)
            m.tube([V(4, 110 * s, 3), V(9, 152 * s, 6)], [7, 5], 4, "wood_log", (None, "wood_end"))
            self.round_solid("haystack", o, 110 * s, 8)
        # barrels, bucket and sack near the item box
        o = pc + V(765, 0, 400)
        m.at(self.up(o), 0.2)
        self.barrel(m, V(0, 0, 0))
        self.barrel(m, V(74, 0, 22), 84, 32, "snow")
        self.bucket(m, V(20, 0, 62), 0.3)
        self.sack(m, V(-62, 0, 34), 2.6, 0.95)
        self.solid("barrels", o + V(20, 0, 20), (190, 130), 0.2)
        # log pile with its chopping block
        o, yaw = pc + V(790, 0, -190), -0.45
        m.at(self.up(o), yaw)
        for k, (x, y) in enumerate(((-52, 23), (0, 25), (52, 22), (-26, 67), (25, 69), (0, 111))):
            m.tube([V(x + self.j(3), y, -78 + self.j(9)), V(x + self.j(3), y, 78 + self.j(9))], [28, 27], 5, "wood_log", ("wood_end", "wood_end"), roll=self.r.random())
        m.tube([V(126, -6, 30), V(126, 46, 30)], [34, 31], 7, "wood_log", (None, "wood_end"))
        m.tube([V(122, 56, 26), V(172, 104, 44)], 5, 3, "wood_log")
        m.box(V(122, 42, 26), (40, 26, 9), "iron", yaw=0.3, skip="", top=0.8, tile=90)
        self.solid("logs", o + Frame(yaw=yaw).d(V(40, 0, 0)), (250, 180), yaw)
        # two lantern posts along the way in
        for x, z, s in ((-170, 950, 1), (178, 1500, -1)):
            o = pc + V(x, 0, z)
            m.at(self.up(o))
            m.tube([V(0, -14, 0), V(4 * s, 226, 0)], [17, 12], 5, "wood_log", (None, "snow"))
            m.tube([V(-16 * s, 196, 0), V(58 * s, 210, 0)], 8, 4, "wood_log", ("wood_end", "wood_end"))
            self.lantern(m, V(46 * s, 204, 0))
            self.round_solid("lanterns", o, 24, 4)
