# Draws the ranch's own pictograms (art/textures/picto.png): six pen signs and the entrance emblem. Original drawings, no game picture used.
# SPDX-License-Identifier: GPL-3.0-or-later
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S = 8  # drawn 8 times larger, then reduced
W = 128
CELLS = {"round": (0, 0, 42, 42), "hex": (43, 0, 85, 42), "pond": (86, 0, 128, 42),
         "terraces": (0, 43, 42, 85), "long": (43, 43, 85, 85), "aviary": (86, 43, 128, 85), "arch": (0, 86, 128, 128)}
INK, LIGHT = (58, 34, 24), (247, 236, 205)


def uv(name):
    """Rectangle of a cell in Blender texture coordinates (v up)."""
    x0, y0, x1, y1 = CELLS[name]
    return ((x0 + 0.5) / W, 1 - (y1 - 0.5) / W, (x1 - 0.5) / W, 1 - (y0 + 0.5) / W)


def driftwood(path, n=64):
    """Pale weathered wood, grain along v, joining on all four sides."""
    rng = np.random.default_rng(8)
    u, v = np.meshgrid(np.arange(n) / n, np.arange(n) / n)
    wob = 0.035 * np.sin(math.tau * (v + 0.2)) + 0.02 * np.sin(math.tau * (2 * v + u))
    g = np.zeros((n, n))
    for k, w in ((3, 0.5), (7, 0.8), (13, 0.7), (21, 0.5)):
        g += w * np.sin(math.tau * (k * (u + wob) + rng.random()) + 1.2 * np.sin(math.tau * (v + rng.random())))
    streak = rng.normal(size=(n, n))
    streak = sum(np.roll(streak, q, 0) for q in range(12)) / 12 ** 0.5
    g = (g + 0.55 * streak) / 1.6
    crack = np.clip(-g - 0.95, 0, 1)[..., None]
    col = np.array([186, 172, 148]) + g[..., None] * np.array([17, 17, 18]) - crack * np.array([120, 116, 104])
    Image.fromarray(np.clip(col, 0, 255).astype("uint8")).quantize(16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(path)


def draw(path):
    rng = random.Random(3)
    im = Image.new("RGB", (W * S, W * S), (178, 128, 74))
    d = ImageDraw.Draw(im)
    ground = {"round": (134, 158, 72), "hex": (168, 104, 66), "pond": (74, 134, 158), "terraces": (116, 130, 158), "long": (204, 150, 62),
              "aviary": (186, 84, 62), "arch": (176, 122, 66)}
    for name, (x0, y0, x1, y1) in CELLS.items():
        d.rectangle([x0 * S, y0 * S, x1 * S, y1 * S], fill=(112, 72, 42))
        m = 3
        d.rounded_rectangle([(x0 + m) * S, (y0 + m) * S, (x1 - m) * S, (y1 - m) * S], 4 * S, fill=ground[name])
        base = ground[name]
        for _ in range(26 if name != "arch" else 70):  # brush strokes and grain
            y = rng.uniform(y0 + m + 1, y1 - m - 1)
            a = rng.uniform(x0 + m + 1, x1 - m - 8)
            k = rng.uniform(0.86, 1.1)
            d.line([a * S, y * S, (a + rng.uniform(4, 10)) * S, (y + rng.uniform(-.6, .6)) * S], fill=tuple(min(255, int(c * k)) for c in base), width=S)

    def at(name):
        x0, y0, x1, y1 = CELLS[name]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return lambda pts: [((cx + x) * S, (cy + y) * S) for x, y in pts]

    def poly(t, pts, fill=LIGHT):
        d.polygon(t(pts), fill=fill)
        q = t(pts)
        d.line(q + q[:2], fill=INK, width=int(1.5 * S), joint="curve")

    def line(t, pts, w, fill=LIGHT, edge=True):
        q = t(pts)
        for width, col in (((w + 2.4), INK), (w, fill)) if edge else ((w, fill),):
            d.line(q, fill=col, width=int(width * S), joint="curve")
            for x, y in q:
                r = width * S / 2
                d.ellipse([x - r, y - r, x + r, y + r], fill=col)

    def disc(t, x, y, r, fill=INK):
        (a, b), = t([(x, y)])
        d.ellipse([a - r * S, b - r * S, a + r * S, b + r * S], fill=fill)

    def oval(t, x, y, rx, ry, fill=LIGHT, edge=1.3):
        (a, b), = t([(x, y)])
        d.ellipse([a - (rx + edge) * S, b - (ry + edge) * S, a + (rx + edge) * S, b + (ry + edge) * S], fill=INK)
        d.ellipse([a - rx * S, b - ry * S, a + rx * S, b + ry * S], fill=fill)

    t = at("round")  # slim head with two long straight horns and ears
    line(t, [(-3, -3), (-8, -14)], 2)
    line(t, [(3, -3), (8, -14)], 2)
    poly(t, [(-5, -2), (-14, -4), (-7, 3)])
    poly(t, [(5, -2), (14, -4), (7, 3)])
    poly(t, [(-6, -4), (6, -4), (6, 4), (2.5, 14), (-2.5, 14), (-6, 4)])
    disc(t, -3, 2, 1.3), disc(t, 3, 2, 1.3), disc(t, 0, 11.5, 1.6)

    t = at("hex")  # round snout between two mushrooms' caps
    poly(t, [(-12, -9), (-4, -11), (-9, -2)])
    poly(t, [(12, -9), (4, -11), (9, -2)])
    oval(t, 0, 2, 12, 10.5)
    oval(t, 0, 5, 6.2, 4.4, (226, 160, 130))
    disc(t, -2.4, 5, 1.4), disc(t, 2.4, 5, 1.4), disc(t, -6, -2, 1.5), disc(t, 6, -2, 1.5)
    poly(t, [(-4, -10), (-2.6, -14), (0, -15.5), (2.6, -14), (4, -10)], (196, 62, 44))

    t = at("pond")  # fin and two waves
    poly(t, [(-13, 0), (-6, -7), (3, -7), (9, -1), (15, -7), (14, 6), (9, 1), (3, 6), (-6, 6)])
    disc(t, -7, -1.5, 1.5)
    line(t, [(-2, -3), (-1, 0), (-2, 3)], 1.2, INK, False)
    for y in (11,):
        line(t, [(-14 + 2 * k, y + 1.6 * math.sin(k * 1.25)) for k in range(15)], 1.6, LIGHT, False)
    line(t, [(-9 + 2 * k, -12 + 1.3 * math.sin(k * 1.25)) for k in range(10)], 1.3, LIGHT, False)

    t = at("terraces")  # steps climbing to a snowy top
    poly(t, [(-15, 14), (-15, 7), (-8, 7), (-8, 1), (-1, 1), (5, -14), (11, -4), (15, 14)], (92, 82, 84))
    poly(t, [(1.6, -5), (5, -14), (10, -5), (7, -3), (5, -6), (3, -2.5)])
    line(t, [(-14, 6), (-9, 6)], 1.8, LIGHT, False)
    line(t, [(-7, 0), (-2, 0)], 1.8, LIGHT, False)

    t = at("long")  # broad three-toed footprint
    oval(t, 0, 5, 9, 7.5)
    for x, y, r in ((-9.5, -5.5, 3.6), (0, -9.5, 4), (9.5, -5.5, 3.6)):
        oval(t, x, y, r, r + 1.2)

    t = at("aviary")  # bird with open wings
    poly(t, [(0, -4), (-7, -11), (-16, -9), (-11, -4), (-13, 0), (-7, 1), (-3, 5), (-4, 13), (0, 10), (4, 13), (3, 5), (7, 1), (13, 0), (11, -4), (16, -9), (7, -11)])
    oval(t, 0, -6, 2.8, 3)
    disc(t, 0, -6.5, 1)

    t = at("arch")  # a hand-like paw inside a horseshoe of fence, with two fir trees
    for sx in (-1, 1):
        for x, k in ((48, 1.0), (34, 0.75)):
            for j in range(3):
                w = (10 - 2.4 * j) * k
                y = (12 - 9 * j) * k
                poly(t, [(sx * x - w, y), (sx * x + w, y), (sx * x, y - 11 * k)], (70, 104, 74))
        line(t, [(sx * 24, 14), (sx * 24, -4)], 2.6)
        line(t, [(sx * 15, 14), (sx * 15, -1)], 2.6)
        line(t, [(sx * 27, 2), (sx * 12, 4)], 2)
        line(t, [(sx * 27, 9), (sx * 12, 10)], 2)
    oval(t, 0, 6, 7.5, 6.5)
    for x, y in ((-9, -3), (-3.3, -8.5), (3.3, -8.5), (9, -3)):
        oval(t, x, y, 2.3, 3.2)

    im = im.filter(ImageFilter.GaussianBlur(S * 0.22)).resize((W, W), Image.LANCZOS)
    pal = [INK, LIGHT, (112, 72, 42), (86, 54, 33), (160, 138, 112), (226, 160, 130), (196, 62, 44), (62, 92, 70), (92, 82, 84)]
    pal += [ground[k] for k in ("round", "hex", "pond", "terraces", "long", "aviary", "arch")]
    table = Image.new("P", (1, 1))
    table.putpalette([c for q in pal for c in q])
    im.quantize(palette=table, dither=Image.Dither.NONE).save(path)
