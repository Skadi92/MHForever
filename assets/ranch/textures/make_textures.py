#!/usr/bin/env python3
"""Paints the ranch's original texture set, from nothing but numbers.

Every picture is painted by procedural brush strokes at four times its size, reduced, sharpened and given a PSP palette
(16 colours for 4-bit, 256 for 8-bit). No picture is read: no game data, no photograph.

Usage: make_textures.py [--out DIR ...] [--only name,name] [--sheet FILE]
Needs numpy, scipy and pillow. Same output on every run (fixed seeds).
"""
import argparse
import math
import os
import zlib
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.spatial import cKDTree

K = 4  # work scale
LIGHT = np.array([-0.5, -0.62, 0.6])
LIGHT = LIGHT / np.linalg.norm(LIGHT)


# ---------------------------------------------------------------- tools
def hexc(s):
    return np.array([int(s[i:i + 2], 16) for i in (0, 2, 4)], float)


def noise(rng, n, sigma):
    """Periodic soft noise, mean 0, deviation 1. sigma in work pixels, or (down, across)."""
    f = ndimage.gaussian_filter(rng.standard_normal((n, n)), sigma, mode="wrap")
    return (f - f.mean()) / (f.std() + 1e-9)


def fbm(rng, n, sigma, octaves=4, gain=0.55):
    s = np.array(sigma if np.ndim(sigma) else (sigma, sigma), float)
    out, a = np.zeros((n, n)), 1.0
    for _ in range(octaves):
        out += a * noise(rng, n, tuple(s))
        s, a = s / 2, a * gain
    return (out - out.mean()) / out.std()


def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def ramp(v, stops):
    """v in 0..1 through evenly spaced colours."""
    c = np.array([hexc(s) for s in stops])
    x = np.clip(v, 0, 1) * (len(c) - 1)
    i = np.minimum(x.astype(int), len(c) - 2)
    f = (x - i)[..., None]
    return c[i] * (1 - f) + c[i + 1] * f


def light(h, k=1.0):
    """Painted light on a periodic height field: 0 in the flat, + lit, - shaded."""
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * k
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * k
    d = np.sqrt(gx * gx + gy * gy + 1)
    return (-gx * LIGHT[0] - gy * LIGHT[1] + LIGHT[2]) / d - LIGHT[2]


class Cells:
    """Irregular cells on a torus, with the distance to the nearest joint."""

    def __init__(self, rng, n, count, stretch=(1, 1), relax=2, warp=0, warp_sigma=12, points=None):
        sx, sy = stretch
        box = np.array([n / sx, n / sy])
        p = rng.random((count, 2)) * box if points is None else np.asarray(points, float) / [sx, sy] % box
        yy, xx = np.mgrid[0:n, 0:n].astype(float)
        for _ in range(relax):
            q = rng.random((count * 60, 2)) * box
            _, i = cKDTree(p, boxsize=box).query(q)
            d = (q - p[i] + box / 2) % box - box / 2
            m = np.stack([np.bincount(i, d[:, k], count) for k in (0, 1)], 1) / np.maximum(np.bincount(i, None, count), 1)[:, None]
            p = (p + m) % box
        if warp:
            xx = xx + warp * noise(rng, n, warp_sigma) + warp * 0.4 * noise(rng, n, warp_sigma / 3)
            yy = yy + warp * noise(rng, n, warp_sigma) + warp * 0.4 * noise(rng, n, warp_sigma / 3)
        q = np.stack([(xx / sx) % box[0], (yy / sy) % box[1]], -1).reshape(-1, 2)
        q = np.minimum(q, np.nextafter(box, 0))
        _, i = cKDTree(p, boxsize=box).query(q, k=4)
        rel = (q[:, None] - p[i] + box / 2) % box - box / 2
        f = (rel ** 2).sum(-1)
        gap = np.sqrt((((p[i[:, 1:]] - p[i[:, :1]] + box / 2) % box - box / 2) ** 2).sum(-1)) + 1e-9
        self.edge = ((f[:, 1:] - f[:, :1]) / (2 * gap)).min(1).reshape(n, n) * min(sx, sy)
        self.id = i[:, 0].reshape(n, n)
        self.dx, self.dy = (rel[:, 0, 0] * sx).reshape(n, n), (rel[:, 0, 1] * sy).reshape(n, n)
        self.count = count

    def each(self, values):
        return np.asarray(values)[self.id]


class Paint:
    """Canvas where every mark wraps round the borders (unless wrap is off)."""

    def __init__(self, arr, wrap=(True, True)):
        self.im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        self.d = ImageDraw.Draw(self.im)
        self.w, self.h = self.im.size
        self.wrap = wrap

    def poly(self, pts, col):
        pts = np.asarray(pts, float)
        x0, y0 = pts.min(0)
        x1, y1 = pts.max(0)
        xs = [0] + ([self.w] if x0 < 0 else []) + ([-self.w] if x1 >= self.w else []) if self.wrap[0] else [0]
        ys = [0] + ([self.h] if y0 < 0 else []) + ([-self.h] if y1 >= self.h else []) if self.wrap[1] else [0]
        col = tuple(int(min(255, max(0, c))) for c in np.atleast_1d(col))
        col = col[0] if len(col) == 1 else col
        for ox in xs:
            for oy in ys:
                self.d.polygon([(x + ox, y + oy) for x, y in pts], fill=col)

    def stroke(self, x, y, ang, length, width, col, bend=0.0, taper=(0.25, 0.0), seg=5):
        """One brush mark from x,y; taper = share of the width left at each end."""
        t = np.linspace(0, 1, seg + 1)
        a = ang + bend * (t - 0.0)
        step = length / seg
        px = x + np.concatenate([[0], np.cumsum(np.cos(a[:-1]) * step)])
        py = y + np.concatenate([[0], np.cumsum(np.sin(a[:-1]) * step)])
        prof = np.where(t < 0.4, taper[0] + (1 - taper[0]) * t / 0.4, 1 - (1 - taper[1]) * (np.maximum(t - 0.4, 0) / 0.6) ** 1.5)
        w = np.maximum(width * prof, 0.5) / 2
        nx, ny = -np.sin(a) * w, np.cos(a) * w
        self.poly(np.concatenate([np.stack([px + nx, py + ny], 1), np.stack([px - nx, py - ny], 1)[::-1]]), col)
        return px[-1], py[-1]

    def blob(self, rng, x, y, rx, ry, col, ang=0.0, rough=0.18, seg=11):
        t = np.arange(seg) * 2 * np.pi / seg
        r = 1 + rng.uniform(-rough, rough, seg)
        px, py = np.cos(t) * r * rx, np.sin(t) * r * ry
        c, s = math.cos(ang), math.sin(ang)
        self.poly(np.stack([x + px * c - py * s, y + px * s + py * c], 1), col)

    def arr(self):
        return np.asarray(self.im).astype(float)


def repaint(arr, rng, count, length, width, angle, jitter=8, wrap=(True, True), bend=0.5, lo=0.5):
    """Goes over a picture with strokes that pick up its colours: turns smooth shading into brushwork."""
    p = Paint(arr, wrap)
    h, w = arr.shape[:2]
    xs, ys = rng.random(count) * w, rng.random(count) * h
    for x, y in zip(xs, ys):
        a = angle[int(y), int(x)] if np.ndim(angle) else angle
        a += rng.normal(0, 0.18) + (math.pi if rng.random() < 0.5 else 0)
        l = length * rng.uniform(lo, 1.5)
        c = arr[int(y), int(x)] + rng.normal(0, jitter) + rng.normal(0, jitter * 0.25, 3)
        p.stroke(x - math.cos(a) * l / 2, y - math.sin(a) * l / 2, a, l, width * rng.uniform(0.6, 1.4), c, rng.normal(0, bend))
    return p.arr()


def pebble(p, rng, x, y, r, base, shade, flat=0.72):
    a = rng.uniform(-0.5, 0.5)
    st = rng.integers(1 << 30)
    k = lambda: np.random.default_rng(st)
    p.blob(k(), x + r * 0.28, y + r * 0.38, r * 1.08, r * flat * 1.08, shade, a)
    p.blob(k(), x, y, r, r * flat, base * 0.8, a)
    p.blob(k(), x - r * 0.1, y - r * 0.12, r * 0.8, r * flat * 0.75, base, a)
    p.blob(k(), x - r * 0.28, y - r * 0.28, r * 0.42, r * flat * 0.36, base * 1.16 + 8, a)


def reduce(arr, sharp=0.55, wrap=(True, True)):
    h, w = arr.shape[:2]
    a = arr.reshape(h // K, K, w // K, K, -1).mean((1, 3))
    if sharp:
        mode = ["wrap" if wrap[1] else "nearest", "wrap" if wrap[0] else "nearest"]
        b = np.stack([ndimage.gaussian_filter(a[..., i], 0.9, mode=mode) for i in range(a.shape[2])], -1)
        a = a + sharp * (a - b)
    return np.clip(a, 0, 255)


def even(arr, sigma=70, amount=0.7):
    """Takes out the wide light and dark areas that betray a tile."""
    lum = arr.mean(-1)
    low = ndimage.gaussian_filter(lum, sigma, mode="wrap")
    return arr * (1 + amount * (lum.mean() / np.maximum(low, 1) - 1))[..., None]


def level(m):
    """Same average in every row and column: no bands when the tile repeats."""
    m = m - ndimage.gaussian_filter1d(m.mean(1), 12, mode="wrap")[:, None]
    return m - ndimage.gaussian_filter1d(m.mean(0), 12, mode="wrap")[None]


BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 - 0.47


def quantise(a, colours, dither=0.35, alpha=None, seed=1):
    """Palette by weighted k-means (rare colours count), faint ordered dither. Returns an indexed picture."""
    h, w = a.shape[:2]
    soft = alpha is not None and len(np.unique(alpha)) > 2
    sc = np.array([0.8, 1.15, 0.65])
    if soft:
        x = np.concatenate([a * sc, alpha[..., None] * 1.1], -1).reshape(-1, 4)
    else:
        x = (a * sc).reshape(-1, 3)
    keep = np.ones(len(x), bool) if alpha is None or soft else alpha.reshape(-1) > 127
    n = colours - (0 if keep.all() else 1)
    uniq, cnt = np.unique((x[keep] / 4).round() * 4, axis=0, return_counts=True)
    wt = cnt ** 0.7
    rng = np.random.default_rng(seed)
    n = min(n, len(uniq))
    c = uniq[[rng.choice(len(uniq), p=wt / wt.sum())]]
    for _ in range(n - 1):
        d = cKDTree(c).query(uniq)[0] ** 2 * wt
        c = np.concatenate([c, uniq[[np.argmax(d * rng.uniform(0.7, 1, len(d)))]]])
    for _ in range(40):
        i = cKDTree(c).query(uniq)[1]
        m = np.bincount(i, wt, len(c))
        new = np.stack([np.bincount(i, wt * uniq[:, k], len(c)) for k in range(x.shape[1])], 1) / np.maximum(m, 1e-9)[:, None]
        c = np.where(m[:, None] > 0, new, c)
    step = np.sort(cKDTree(c).query(c, k=2)[0][:, 1])[len(c) // 2] if len(c) > 1 else 0
    b = np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w].reshape(-1, 1)
    idx = cKDTree(c).query(x + b * step * dither * np.array([1, 1, 1, 0])[:x.shape[1]])[1]
    pal = np.zeros((len(c), 4))
    pal[:, :3] = c[:, :3] / sc
    pal[:, 3] = c[:, 3] / 1.1 if soft else 255
    if not keep.all():  # one transparent entry, coloured like the picture so that filtering leaves no fringe
        pal = np.concatenate([[[*(a.reshape(-1, 3)[keep].mean(0) * 0.8), 0]], pal])
        idx = np.where(keep, idx + 1, 0)
    pal = np.clip(pal.round(), 0, 255).astype(np.uint8)
    im = Image.fromarray(idx.reshape(h, w).astype(np.uint8), "P")
    im.putpalette(pal[:, :3].tobytes(), "RGB")
    if (pal[:, 3] < 255).any():
        im.info["transparency"] = pal[:, 3].tobytes()
    return im


# ---------------------------------------------------------------- ground
GRASS = ["38451f", "56672c", "75853b", "949f4c", "b3b665", "d2cd8a"]  # light enough for the vertex colours to darken it
DIRT = ["4a4034", "63574a", "7a6c5b", "8f806c", "a39580", "b9ac97"]
TROD = ["7f6f5e", "978674", "aa9a87", "baab98", "c8bba9", "d8cdbd"]  # paths: pale, worn smooth


def blades(p, rng, n, count, tone, size=1.0, mask=None):
    """Short blades in clumps, dark ones first."""
    clump = Cells(rng, n, 120, warp=6)
    lean = rng.normal(0, 0.55, clump.count)
    hue = rng.normal(0, 1, clump.count)
    for i in range(count):
        t = i / count
        x, y = rng.random(2) * n
        xi, yi = int(x), int(y)
        if mask is not None and mask[yi, xi] < rng.random():
            continue
        c = clump.id[yi, xi]
        up = clump.dy[yi, xi] / 30
        v = np.clip(0.30 + 0.38 * t + tone[yi, xi] * 0.09 - up * 0.10 + rng.normal(0, 0.10), 0, 1)
        col = ramp(np.array(v), GRASS)
        if rng.random() < 0.10:
            col = col * 0.5 + hexc("a89a66") * 0.5 * (0.6 + 0.5 * t)
        col = col + np.array([5, 1, -3]) * hue[c]
        a = -math.pi / 2 + lean[c] + clump.dx[yi, xi] * 0.018 + rng.normal(0, 0.28)
        p.stroke(x, y, a, rng.uniform(13, 30) * size, rng.uniform(3.2, 6.0) * size, col, rng.normal(0, 0.7), (0.7, 0.05), 4)


def grass_field(rng, n):
    tone = level(fbm(rng, n, 22, 3)) * 0.8
    soft = level(fbm(rng, n, 30, 2))  # wide soft tufts, lit on top: the lawn reads as masses, not as hairs
    a = ramp(0.46 + 0.07 * tone + 0.9 * light(soft * 9), GRASS)
    p = Paint(repaint(a, rng, 2600, 34, 13, -math.pi / 2 + 0.4 * noise(rng, n, 40), 5))
    blades(p, rng, n, 2300, tone + 1.5 * soft, 1.25)
    return p


def t_grass(rng, n):
    p = grass_field(rng, n)
    return even(p.arr())


def dirt_field(rng, n, pebbles=150, ramp_=None, calm=1.0):
    """Trodden earth: flat worn patches, crumbs, sunk pebbles."""
    h = level(fbm(rng, n, 26, 4, 0.55))
    c = Cells(rng, n, 170, (1.5, 1), 1, 9, 12)
    worn = c.each(rng.normal(0, 0.045, 170))
    a = ramp(0.52 + worn * calm + 0.05 * h + 0.7 * light(h * 5 * calm), ramp_ or DIRT)
    a = a + 4 * noise(rng, n, 40)[..., None] * np.array([1, 0, -1])
    p = Paint(a)
    for i in range(3600):  # dabs, not strands
        x, y = rng.random(2) * n
        r = rng.uniform(3, 8)
        p.blob(rng, x, y, r * 1.5, r * 0.75, a[int(y), int(x)] + rng.normal(0, 10 * calm) + rng.normal(0, 2, 3), rng.normal(0, 0.4), 0.3, 8)
    for _ in range(300):
        x, y = rng.random(2) * n
        q = a[int(y), int(x)]
        r = rng.uniform(2.5, 5.5)
        p.blob(rng, x + 1.5, y + 2.5, r * 1.3, r * 0.8, q * (1 - 0.38 * calm), 0, 0.3, 8)
        p.blob(rng, x, y, r * 1.1, r * 0.7, q * 1.14 + 5, 0, 0.3, 8)
    for r in np.sort(rng.gamma(2.0, 2.4, pebbles) + 3):
        x, y = rng.random(2) * n
        tint = [hexc("9a9284"), hexc("8a8378"), hexc("a39a86"), hexc("7f7a74")][rng.integers(4)]
        tint = tint * (1 if calm == 1 else 1.22)
        pebble(p, rng, x, y, min(r, 15 * calm), tint * rng.uniform(0.86, 1.06), hexc("463c31") if calm == 1 else hexc("8a7a68"))
    return p


def t_path(rng, n):
    return even(dirt_field(rng, n, 46, TROD, 0.5).arr())


def t_mud(rng, n):
    MUD = ["2b231c", "3d3228", "514335", "665543", "7c6a55", "978570"]
    h = level(fbm(rng, n, 15, 3, 0.45))
    for _ in range(22):  # hoof prints: two slots each
        x, y = rng.random(2) * n
        a = rng.uniform(0, math.pi)
        yy, xx = np.mgrid[0:n, 0:n]
        dx, dy = (xx - x + n / 2) % n - n / 2, (yy - y + n / 2) % n - n / 2
        u, v = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
        for s in (-1, 1):
            r = np.sqrt((u / 15) ** 2 + ((v - s * 8.5) / 6.5) ** 2)
            h = h - 1.0 * np.clip(1.25 - r, 0, 0.8) + 0.4 * np.exp(-((r - 1.45) / 0.25) ** 2)
    l = light(h * 6)
    a = ramp(0.47 + 0.05 * h + 0.8 * l, MUD)
    a = repaint(a, rng, 5200, 11, 8, 0.1, 5)
    wet = h - np.quantile(h, 0.09)
    pool = ramp(0.38 + 0.2 * noise(rng, n, (6, 26)) + 0.15 * noise(rng, n, 30), ["322d28", "45423d", "5b5c59", "7d8585"])
    a = np.where((wet < 0)[..., None], pool, a)
    rim = np.exp(-(wet / 0.09) ** 2)[..., None]
    a = a * (1 - 0.35 * rim)
    gl = (l > np.quantile(l, 0.987)) & (wet > 0.1)
    a = np.where(gl[..., None], a * 0.45 + hexc("b9bdb8") * 0.55, a)
    return even(a)


def t_sand(rng, n):
    SAND = ["7c6f5c", "94866f", "a99b82", "bcae94", "cdc1a8", "ddd4bf"]
    yy, xx = np.mgrid[0:n, 0:n] / n
    w = 0.9 * noise(rng, n, 46) + 0.35 * noise(rng, n, 18)
    rip = np.sin(2 * np.pi * (9 * yy + xx) + w * 1.7)
    h = rip * (0.75 + 0.35 * noise(rng, n, 40)) + 0.5 * fbm(rng, n, 16, 3)
    a = ramp(0.52 + 0.05 * h + 1.0 * light(h * 6), SAND)
    a = repaint(a, rng, 5200, 24, 5, -0.1 + 0.15 * noise(rng, n, 40), 5)
    p = Paint(a)
    for _ in range(420):
        x, y = rng.random(2) * n
        r = rng.uniform(1.8, 3.2)
        p.blob(rng, x, y, r, r, a[int(y), int(x)] * (0.74 if rng.random() < 0.6 else 1.16))
    for _ in range(26):
        x, y = rng.random(2) * n
        pebble(p, rng, x, y, rng.uniform(4, 9), [hexc("9b958a"), hexc("b3a791"), hexc("857d72")][rng.integers(3)], hexc("6f6250"))
    return even(p.arr())


def strands(rng, n, count, stops, ang, spread, length, width, base, lo=0.12, hi=0.8):
    """Loose straw: dark strands under, pale ones on top, each with its shadow."""
    p = Paint(np.zeros((n, n, 3)) + hexc(base))
    tint = [np.array([6, 2, -6]), np.array([-4, -1, 3]), np.array([0, 0, 0])]
    for i in range(count):
        t = i / count
        x, y = rng.random(2) * n
        a = (ang if np.ndim(ang) == 0 else ang[int(y), int(x)]) + rng.normal(0, spread)
        l, w = length * rng.uniform(0.5, 1.4), width * rng.uniform(0.6, 1.3)
        v = np.clip(lo + (hi - lo) * t + rng.normal(0, 0.11), 0, 1)
        c = ramp(np.array(v), stops) + tint[rng.integers(3)]
        b = rng.normal(0, 0.22)
        if t > 0.35:
            p.stroke(x + 2, y + 3.5, a, l, w * 1.15, c * 0.42, b, (0.8, 0.5))
        p.stroke(x, y, a, l, w, c, b, (0.8, 0.5))
        if t > 0.6:
            p.stroke(x - 0.3, y - w * 0.22, a, l * 0.9, w * 0.4, c * 1.14 + 8, b, (0.5, 0.2))
    return p


STRAW = ["3b3124", "5c4d35", "7f6c4b", "a08a63", "bda87f", "d8c8a2"]


def t_straw(rng, n):
    return even(strands(rng, n, 2100, STRAW, 0.0, 1.6, 74, 6.0, "3b3022", 0.12, 0.82).arr())


def t_hay(rng, n):
    HAY = ["3a3423", "5b5236", "7d714b", "9c8e61", "b6a87a", "d0c49c"]
    return even(strands(rng, n, 3600, HAY, 0.12 + 0.25 * noise(rng, n, 50), 0.34, 62, 4.6, "352e1d", 0.08, 0.80).arr())


def t_snow(rng, n):
    SNOW = ["98a9c2", "b0bfd3", "c6d2e1", "d9e2ec", "e9eef4", "f8fafb"]
    h = level(fbm(rng, n, (26, 40), 4, 0.42))
    a = ramp(0.74 + 0.04 * h + 0.85 * light(h * 6), SNOW)
    a = repaint(a, rng, 3600, 24, 10, 0.1 + 0.25 * noise(rng, n, 40), 2.5)
    p = Paint(a)
    for _ in range(90):
        x, y = rng.random(2) * n
        c = a[int(y), int(x)]
        up = rng.random() < 0.5
        p.stroke(x, y, rng.normal(0.1, 0.3), rng.uniform(9, 24), rng.uniform(3, 5), c * 0.5 + (hexc("ffffff") if up else hexc("a3b3ca")) * 0.5, rng.normal(0, 0.5))
    for _ in range(80):
        x, y = rng.random(2) * n
        p.blob(rng, x, y, 2.6, 2.6, hexc("ffffff") if rng.random() < 0.6 else hexc("a9b8cd"))
    return even(p.arr(), 60, 0.8)


# ---------------------------------------------------------------- stone
STONE = ["2b2f36", "474e58", "626a74", "7d858d", "979ea3", "b3b8ba", "d2d4d2"]  # cold grey, as under a mountain sky


def facets(rng, n, count, stretch, warp, tilt=1.0):
    """Broken rock: each cell is a block with a lit face and a shaded face meeting on a ridge."""
    c = Cells(rng, n, count, stretch, 1, warp, 20)
    g = rng.uniform(0, 2 * np.pi, count)
    s = c.dx * c.each(np.cos(g)) + c.dy * c.each(np.sin(g)) + c.each(rng.normal(0, 8, count))
    toward = np.cos(g) * LIGHT[0] + np.sin(g) * LIGHT[1]  # the face that looks at the light is the bright one
    v = np.where(s > 0, 1, -1) * c.each(toward) * 0.13 * tilt
    v = v + c.each(np.clip(rng.normal(0, 0.035, count), -0.05, 0.05)) - c.dy * 0.0006
    return c, v


def rockface(rng, n, big, mid, small, stretch, angle):
    c1, v1 = facets(rng, n, big, stretch, 7, 0.9)
    c2, v2 = facets(rng, n, mid, stretch, 5, 0.8)
    c3, v3 = facets(rng, n, small, (1, 1), 4, 0.45)
    h = fbm(rng, n, 12, 4, 0.6)
    v = 0.52 + v1 * 1.1 + v2 * 0.7 + v3 * 0.25 + 0.6 * light(h * 2.2) + 0.06 * fbm(rng, n, 40, 2)
    a = ramp(v, STONE)
    warm = fbm(rng, n, 34, 3)
    a = a + warm[..., None] * np.array([2.5, 0.5, -2.5])
    a = repaint(a, rng, 3000, 34, 12, angle, 7)  # broad strokes along the rock
    b1, b2 = c1.edge, c2.edge
    some = c2.each(rng.random(mid)) > 0.62
    lit1 = np.roll(b1, (-5, -4), (0, 1))
    a = a * (1 + 0.20 * np.exp(-(lit1 / 3.0) ** 2) * (b1 > 3))[..., None]
    a = a * (1 - 0.52 * np.exp(-(b1 / np.clip(2.4 + 1.9 * h, 0.8, 5.5)) ** 2))[..., None]
    a = a * (1 - 0.26 * np.exp(-(b2 / 2.0) ** 2) * some)[..., None]
    p = Paint(a)
    for _ in range(90):  # chips: a light edge over a dark one
        x, y = rng.random(2) * n
        c = a[int(y), int(x)]
        g = angle + rng.normal(0, 0.5)
        l = rng.uniform(8, 24)
        p.stroke(x, y, g, l, 3.4, c * 1.22 + 8, rng.normal(0, 0.5))
        p.stroke(x + 2, y + 3, g, l, 3.0, c * 0.6, rng.normal(0, 0.5))
    return p.arr(), h, c1


def t_rock(rng, n):
    a, h, _ = rockface(rng, n, 6, 20, 60, (1.3, 1), 0.3)
    p = Paint(a)
    lich = noise(rng, n, 30)
    for _ in range(360):
        x, y = rng.random(2) * n
        if lich[int(y), int(x)] > 0.9:
            r = rng.uniform(2.5, 7)
            p.blob(rng, x, y, r, r * 0.7, a[int(y), int(x)] * 0.55 + hexc("8d9168") * 0.45, rough=0.35)
    return even(p.arr())


def cliff_field(n):
    rng = np.random.default_rng(4107)
    a, h, c = rockface(rng, n, 8, 24, 60, (1, 2.3), 1.40)
    lum = 1 + 0.05 * noise(rng, n, (70, 6))  # water streaks
    return even(a * lum[..., None], 80, 0.6), h, c


def t_cliff(rng, n):
    return cliff_field(n)[0]


def t_cliff_snow(rng, n):
    """Same rock as cliff: its bottom edge carries on the top of a cliff tile; snow gathers on the ledges and the crown."""
    a, h, c = cliff_field(n)
    y = np.linspace(1, 0, n)[:, None]
    tongue = noise(rng, n, (70, 13))[:1] * 0.20 + noise(rng, n, (70, 34))[:1] * 0.16  # snow runs down the gullies
    ledge = np.clip(-c.dy / 55, -1, 1) * 0.42 + 0.17 * noise(rng, n, (9, 22))
    cov = y * 2.7 - 1.62 + (tongue + ledge) * sstep(0.05, 0.4, y) * sstep(1.05, 0.72, y)
    cov = ndimage.gaussian_filter(cov, 4, mode=("nearest", "wrap")) - 0.2 * sstep(0.1, 0, y)
    snow_h = ndimage.gaussian_filter(np.clip(cov, 0, 0.8), 5) * 18 + fbm(rng, n, 24, 3, 0.4) * 3
    s = ramp(0.76 + 0.8 * light(snow_h), ["8296b4", "a5b5cc", "c3cfdf", "dae2ec", "ecf0f5", "fafbfc"])
    s = repaint(s, rng, 3000, 22, 7, 0.2, 4, (True, False))
    shade = np.clip(1 - np.abs(cov + 0.05) / 0.09, 0, 1)[..., None] * sstep(0, 0.1, y)[..., None]
    a = a * (1 - 0.38 * shade)
    a = a * (1 - 0.25 * y[..., None]) + hexc("8a9ab4") * 0.25 * y[..., None] * (a / 130)
    a = np.where((cov > 0)[..., None], s, a)
    p = Paint(a, (True, False))
    for _ in range(700):  # powder caught in the cracks
        x, yy = rng.random() * n, rng.random() ** 1.5 * n * 0.8
        k = cov[int(yy), int(x)]
        if -0.35 < k < -0.02:
            p.stroke(x, yy, rng.normal(0.2, 0.4), rng.uniform(6, 15), rng.uniform(2.5, 4.5), hexc("cfd9e6") * rng.uniform(0.85, 1.05), 0.2)
    return p.arr()


def t_stonewall(rng, n):
    """Dry-stone wall: uneven courses of flat stones, each with its own form, small ones wedged between."""
    rows = np.array([86, 62, 104, 70, 96, 94], float)
    rows *= n / rows.sum()
    yy, xx = np.mgrid[0:n, 0:n].astype(float)
    wy = 6 * noise(rng, n, (44, 60)) + 2.5 * noise(rng, n, 9)
    wx = 5 * noise(rng, n, 26) + 2.5 * noise(rng, n, 9)
    best, ids = np.full((n, n), -99.0), np.zeros((n, n), int)
    DX, DY = np.zeros((n, n)), np.zeros((n, n))
    k, y = 0, 0.0
    for hgt in rows:
        ws = rng.uniform(0.75, 2.1, max(4, round(n / (hgt * 1.35)))) * hgt
        ws *= n / ws.sum()
        x = rng.uniform(0, n)
        for w in ws:
            parts = [(x + w / 2, y + hgt / 2, w, hgt)]
            if rng.random() < 0.10 and hgt > 90:  # two thin stones instead of one
                f = rng.uniform(0.4, 0.6)
                parts = [(x + w / 2, y + hgt * f / 2, w, hgt * f), (x + w / 2, y + hgt * (1 + f) / 2, w, hgt * (1 - f))]
            for cx, cy, sw, sh in parts:
                dx, dy = (xx + wx - cx + n / 2) % n - n / 2, (yy + wy - cy + n / 2) % n - n / 2
                g = rng.normal(0, 0.05)
                u, v = dx + g * dy, dy - g * dx + dx * np.clip(rng.normal(0, 0.02), -0.03, 0.03)
                rad = rng.uniform(0.18, 0.42) * min(sw, sh)
                qx = np.abs(u) * (1 + np.sign(v) * rng.uniform(-0.1, 0.1)) - sw / 2 + rad
                qy = np.abs(v) - sh / 2 + rad
                sd = rad - np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) - np.minimum(np.maximum(qx, qy), 0)
                m = sd > best
                best, ids = np.where(m, sd, best), np.where(m, k, ids)
                DX, DY = np.where(m, dx, DX), np.where(m, dy, DY)
                k += 1
            x += w
        y += hgt
    e = best
    per = lambda sd: np.clip(rng.normal(0, sd, k), -1.8 * sd, 1.8 * sd)[ids]
    dome = 1 - np.clip(1 - e / 15, 0, 1) ** 2.2
    rough = fbm(rng, n, (8, 13), 3)
    hh = dome * 15 + DX * per(0.10) + DY * per(0.10) + rough * 1.3
    hue = per(1.0)
    a = ramp(0.53 + per(0.075) + 0.36 * light(hh) - DY * 0.0012 + 0.02 * rough, STONE)
    a = a + hue[..., None] * np.array([5, 0.5, -5.5])
    a = repaint(a, rng, 4600, 18, 6, 0.1, 6)
    p = Paint(a)
    for _ in range(190):
        x, y = rng.random(2) * n
        if e[int(y), int(x)] > 8:
            q = a[int(y), int(x)]
            g = rng.normal(0.1, 0.4)
            p.stroke(x, y, g, rng.uniform(8, 28), 3, q * 0.68, rng.normal(0, 0.5))
            p.stroke(x + 1, y + 3, g, rng.uniform(8, 22), 2.5, q * 1.15 + 6, rng.normal(0, 0.5))
    a = p.arr()
    joint = sstep(4.5, 0.5, e + 0.8 * rough)[..., None]
    a = a * (1 - joint) + (hexc("2b2824") + 5 * rough[..., None]) * joint
    p = Paint(a)
    patch = noise(rng, n, 30)
    for _ in range(1100):  # moss on the upper edges
        x, y = rng.random(2) * n
        i = (int(y), int(x))
        if 0 < e[i] < 10 and DY[i] < 0 and patch[i] > 0.55:
            p.blob(rng, x, y, rng.uniform(3, 6), rng.uniform(2, 3.5), ramp(np.array(rng.uniform(0.25, 0.7)), GRASS), rough=0.4)
    return even(p.arr(), 80, 0.6)


# ---------------------------------------------------------------- wood
WOOD = ["2c211a", "49382b", "67513e", "846b53", "9f866b", "b9a387", "d0bea3"]


def grain(rng, n, x0, w, tone, warmth, knots, p, density=1.0, y0=0, y1=None, hard=1.0):
    """Long fibres along the height on a strip x0..x0+w; they part round the knots. Wraps in height."""
    y1 = n if y1 is None else y1
    full = y1 - y0 >= n
    kn = [(x0 + rng.uniform(0.25, 0.75) * w, rng.uniform(y0 + 40, y1 - 40), rng.uniform(6, 10)) for _ in range(knots)]
    wob = [(rng.integers(1, 3), rng.uniform(0, 6.28), rng.uniform(1, 3.5)) for _ in range(2)]

    def bendx(x, y):
        dx = sum(a * np.sin(2 * np.pi * f * y / n + ph) for f, ph, a in wob)
        for kx, ky, r in kn:
            d = (y - ky + n / 2) % n - n / 2
            s = np.sign(x - kx) or 1
            dx = dx + s * r * 1.5 * np.exp(-(d / (r * 2.6)) ** 2) * np.exp(-abs(x - kx) / (r * 2.2))
        return x + dx

    def fibre(x, y, l, wd, col):
        t = np.linspace(0, 1, max(5, int(l / 12)))
        yy = y + t * l
        if not full:
            yy = np.clip(yy, y0, y1)
        xx = np.clip(bendx(x, yy), x0 + 0.5, x0 + w - 0.5)
        pr = np.sin(np.pi * np.clip(t * 0.92 + 0.06, 0, 1)) ** 0.5 * wd / 2
        p.poly(np.concatenate([np.stack([xx - pr, yy], 1), np.stack([xx + pr, yy], 1)[::-1]]), col)

    def col(v):
        return ramp(np.array(np.clip(v, 0.02, 0.98)), WOOD) + warmth * np.array([6, 1, -6])

    p.poly([(x0, y0), (x0 + w, y0), (x0 + w, y1), (x0, y1)], col(tone))
    lanes = rng.normal(0, 0.05, 64)
    for i in range(int(w * (y1 - y0) / 190 * density)):
        x = x0 + rng.random() * w
        v = tone + lanes[int((x - x0) / 7) % 64] + rng.normal(0, 0.065 * hard)
        fibre(x, y0 + rng.random() * (y1 - y0), rng.uniform(50, 190), rng.uniform(3, 7), col(v))
    for i in range(int(w * (y1 - y0) / 2300 * density)):
        x = x0 + rng.random() * w
        y, l = y0 + rng.random() * (y1 - y0), rng.uniform(50, 210)
        wd = rng.uniform(2.4, 4.2)
        fibre(x + wd * 0.8, y, l, wd * 0.9, col(tone + 0.17 * hard))
        fibre(x, y, l, wd, col(tone - 0.25 * hard))
    for kx, ky, r in kn:
        for q, v in ((1.35, -0.10), (1.05, -0.30), (0.75, -0.14), (0.42, -0.36)):
            p.blob(rng, kx, ky, r * q * 0.8, r * q * 1.25, col(tone + v), rough=0.08)


def nail(p, x, y, r=4.2):
    p.blob(np.random.default_rng(1), x + 1.5, y + 2.5, r * 1.25, r * 1.25, hexc("2a201a"), rough=0.05)
    p.blob(np.random.default_rng(1), x, y, r, r, hexc("56504a"), rough=0.05)
    p.blob(np.random.default_rng(1), x - 1.2, y - 1.4, r * 0.45, r * 0.45, hexc("a8a298"), rough=0.05)


def board(rng, p, n, x0, w, tone, warmth, knots, y0=0, y1=None, gap=4.5, ends=False, nails=True):
    grain(rng, n, x0, w, tone, warmth, knots, p, y0=y0, y1=y1)
    y1 = n if y1 is None else y1
    c = lambda v: ramp(np.array(np.clip(v, 0, 1)), WOOD) + warmth * np.array([6, 1, -6])
    ys = np.linspace(y0, y1, 25)
    j = rng.uniform(-1.3, 1.3, 25)
    j[-1] = j[0]
    side = lambda a, b, col: p.poly(np.concatenate([np.stack([a + j, ys], 1), np.stack([b + j, ys], 1)[::-1]]), col)
    side(x0 + gap * 0.5, x0 + gap * 0.5 + 3.6, c(tone + 0.20))
    side(x0 + w - gap * 0.5 - 4.5, x0 + w - gap * 0.5, c(tone - 0.22))
    side(x0 - gap * 0.5, x0 + gap * 0.5, hexc("1f1814"))
    if ends:
        p.poly([(x0, y0 - 2.5), (x0 + w, y0 - 2.5), (x0 + w, y0 + 2.5), (x0, y0 + 2.5)], hexc("1f1814"))
        p.poly([(x0 + 3, y0 + 2.5), (x0 + w - 4, y0 + 2.5), (x0 + w - 4, y0 + 6), (x0 + 3, y0 + 6)], c(tone + 0.2))
        for xx in ((x0 + w * 0.28, x0 + w * 0.72) if nails else ()):
            nail(p, xx, y0 + 15)
            nail(p, xx, y0 - 13)


def t_wood_planks(rng, n):
    p = Paint(np.zeros((n, n, 3)))
    widths = np.array([98, 84, 116, 92, 122], float)
    widths *= n / widths.sum()
    x = 0.0
    cuts = [140, 395, 60, 300, 470]
    for i, w in enumerate(widths):
        t = [0.50, 0.43, 0.56, 0.47, 0.53][i]
        board(rng, p, n, x, w, t, [0.5, -0.3, 0.2, 0.9, -0.5][i], [1, 0, 1, 1, 0][i], cuts[i], cuts[i] + n, ends=True)
        x += w
    # the first gap again: the last board ran over it at the seam
    p.poly([(-2.2, 0), (2.2, 0), (2.2, n), (-2.2, n)], hexc("1f1814"))
    return p.arr()


def t_wood_log(rng, n):
    """Peeled log: u goes round the trunk, v along it. Long drying cracks, scraps of bark."""
    p = Paint(np.zeros((n, n, 3)))
    grain(rng, n, 0, n, 0.50, 0.35, 0, p, 1.1)
    for kx, ky, r in ((120, 90, 10), (370, 330, 11)):
        for q, v in ((1.6, 0.40), (1.25, 0.28), (0.95, 0.46), (0.5, 0.20)):
            p.blob(rng, kx, ky, r * q, r * q * 1.2, ramp(np.array(v), WOOD), rough=0.1)
    for _ in range(26):  # cracks
        x, y = rng.random(2) * n
        l = rng.uniform(70, 230)
        b = rng.normal(0, 0.08)
        p.stroke(x + 4, y, math.pi / 2, l, 4.5, hexc("bda88b"), b, (0.1, 0), 9)
        p.stroke(x, y, math.pi / 2, l, rng.uniform(4, 7.5), hexc("2e231b"), b, (0.1, 0), 9)
    bark = level(fbm(rng, n, (64, 11), 4, 0.5))
    bk = ramp(0.36 + 1.0 * light(fbm(rng, n, (14, 6), 3) * 3.2), ["241c17", "3c3027", "56473a", "6f5f4f", "8a7a68"])
    bk = repaint(bk, rng, 2600, 26, 6, math.pi / 2, 7)
    t = np.quantile(bark, 0.92)
    a = p.arr()
    sh = np.roll(bark, (5, 5), (0, 1)) > t
    a = np.where(sh[..., None], a * 0.5, a)
    a = np.where((bark > t)[..., None], bk, a)
    rim = (bark > t) & (np.roll(bark, (4, 3), (0, 1)) <= t)
    a = np.where(rim[..., None], a * 1.35 + 12, a)
    return even(a, 70, 0.5)


def t_wood_end(rng, n):
    yy, xx = np.mgrid[0:n, 0:n] - n / 2 + 0.5
    cx, cy = 6, -5
    th = np.arctan2(yy - cy, xx - cx)
    R = np.hypot(xx, yy) / (n / 2)
    wob = sum(rng.uniform(0.008, 0.02) * np.cos(k * th + rng.uniform(0, 6.28)) for k in (2, 3, 5, 9))
    r = np.hypot(xx - cx * (1 - R), yy - cy * (1 - R)) / (n / 2) * (1 + wob)
    ring = 0.5 + 0.5 * np.cos(2 * np.pi * (r * 6.6 + 0.25 * np.sin(r * 9)))
    v = 0.66 - 0.30 * ring ** 2.2 - 0.12 * (1 - r) + 0.03 * np.cos(th + 2.3) * 2
    a = ramp(v, WOOD)
    a = repaint(a, rng, 1100, 14, 4, th + math.pi / 2, 8, (False, False), 0.3)
    p = Paint(a, (False, False))
    for g, l in ((0.4, 0.8), (1.9, 0.55), (2.9, 0.75), (4.1, 0.5), (5.2, 0.82)):
        e = n / 2 * 0.86
        p.stroke(n / 2 + math.cos(g) * e, n / 2 + math.sin(g) * e, g + math.pi, e * l, 7, hexc("2e231b"), rng.normal(0, 0.15), (0.9, 0))
    p.blob(rng, n / 2 + cx, n / 2 + cy, 6, 6, hexc("3a2b20"))
    a = p.arr()
    bark = ramp(0.45 + 0.3 * noise(rng, n, 4), ["241c17", "3c3027", "594a3c", "74634f"])
    a = np.where((R * (1 + wob) > 0.90)[..., None], bark, a)
    a = np.where((np.abs(R * (1 + wob) - 0.875) < 0.022)[..., None], hexc("c4ac8b"), a)
    return a


def t_wicker(rng, n):
    """Woven hurdle: withies go in front of and behind upright stakes."""
    WIC = ["2a2018", "4a3928", "6b543a", "8b704e", "a78c66", "c3aa82"]
    p = Paint(np.zeros((n, n, 3)) + hexc("201812"))
    step, rows = n // 4, 16
    rh = n / rows
    for front in (0, 1):
        if front:  # the stakes stand between the far withies and the near ones
            for s in range(4):
                x = s * step + step / 2 + rng.uniform(-4, 4)
                for q, v in ((26, 0.18), (19, 0.42), (9, 0.60)):
                    p.poly([(x - q / 2 - (26 - q) * 0.12, 0), (x + q / 2 - (26 - q) * 0.12, 0), (x + q / 2 - (26 - q) * 0.12, n), (x - q / 2 - (26 - q) * 0.12, n)], ramp(np.array(v), WIC))
        for r in range(rows):
            y = (r + 0.5) * rh
            tr = np.random.default_rng(900 + r)
            tone, hue = tr.normal(0, 0.07), tr.normal(0, 1)
            xs = np.arange(0, n + 1, 8.0)
            ph = (r % 2) * math.pi
            z = np.cos(np.pi * (xs - step / 2) / step + ph)  # +1 in front of a stake, -1 behind
            dy = 2.2 * np.sin(2 * np.pi * xs / n * tr.integers(1, 3) + tr.uniform(0, 6.28))
            for i in range(len(xs) - 1):
                zz = (z[i] + z[i + 1]) / 2
                if (front == 1) != (zz > -0.15):
                    continue
                x0, x1 = xs[i] - 0.5, xs[i + 1] + 0.5
                hw = rh * 0.56
                v = 0.43 + tone + 0.22 * zz
                for top, bot, dv in ((-hw, hw, -0.27), (-hw * 0.86, hw * 0.55, 0), (-hw * 0.66, -hw * 0.12, 0.17)):
                    c = ramp(np.array(np.clip(v + dv, 0, 1)), WIC) + hue * np.array([5, 0, -5])
                    p.poly([(x0, y + dy[i] + top), (x1, y + dy[i + 1] + top), (x1, y + dy[i + 1] + bot), (x0, y + dy[i] + bot)], c)
    a = p.arr()
    p = Paint(a)
    for _ in range(420):
        x, y = rng.random(2) * n
        c = a[int(y), int(x)]
        if c.sum() > 190:
            p.stroke(x, y, rng.normal(0, 0.06), rng.uniform(14, 44), 2.6, c * rng.choice([0.66, 1.2]), 0)
    return p.arr()


def t_rope(rng, n):
    """Laid rope, v along its length, u round it."""
    ROPE = ["3a2e20", "5d4b35", "80694c", "a08865", "bda683", "d6c4a3"]
    yy, xx = np.mgrid[0:n, 0:n] / n
    s = (yy * 4 + xx * 2) % 1
    v = 0.16 + 0.68 * np.sin(np.pi * s) ** 0.8 - 0.20 * (s - 0.4)
    p = Paint(ramp(v, ROPE))
    a = p.arr()
    for _ in range(900):
        x, y = rng.random(2) * n
        g = -math.atan2(2, 4) - 0.38
        l = rng.uniform(14, 30)
        p.stroke(x, y, g, l, rng.uniform(2.5, 4), a[int(y), int(x)] * rng.choice([0.72, 0.9, 1.12, 1.25]), 0.15)
    return np.where((v < 0.24)[..., None], a * 0.8, p.arr())


def t_iron(rng, n):
    IR = ["1f2022", "35363a", "4c4e52", "66686b", "858685", "a9a9a4"]
    c = Cells(rng, n, 34, warp=3, relax=1)
    h = -np.exp(-((np.hypot(c.dx, c.dy)) / 20) ** 2) * 9 + fbm(rng, n, 8, 3) * 0.8
    a = ramp(0.42 + 0.55 * light(h) + c.each(rng.normal(0, 0.04, 34)), IR)
    a = repaint(a, rng, 800, 14, 5, 0.4, 5)
    rust = fbm(rng, n, 18, 4, 0.65)
    k = sstep(1.1, 2.0, rust)[..., None] * 0.7
    a = a * (1 - k) + ramp(0.4 + 0.25 * noise(rng, n, 4), ["3a2218", "6b3d26", "91582f", "a87545"]) * k
    p = Paint(a)
    for _ in range(36):
        x, y = rng.random(2) * n
        p.stroke(x, y, rng.normal(0.1, 0.5), rng.uniform(10, 30), 2.5, a[int(y), int(x)] * 1.3 + 14, 0)
    return p.arr()


def t_thatch(rng, n):
    """Courses of reed, butts downward, each course shading the next one. Rows run along u."""
    TH = ["33291c", "54452d", "766241", "957e56", "b09a70", "ccb98f"]
    p = Paint(np.zeros((n, n, 3)) + hexc("2f261a"))
    rows = 4
    rh = n / rows
    for r in range(rows):  # lower courses first: the one above overlaps them
        y0 = (rows - 1 - r) * rh
        sag = np.cumsum(rng.normal(0, 1, 32))
        sag = (sag - np.linspace(0, sag[-1], 32)) * 1.6
        for i in range(560):
            t = i / 560
            x = rng.random() * n
            k = sag[int(x / n * 32) % 32]
            end = y0 + rh + 10 + k + rng.uniform(-9, 9)
            l = rng.uniform(0.85, 1.35) * rh
            v = np.clip(0.22 + 0.48 * t + rng.normal(0, 0.10), 0, 1)
            c = ramp(np.array(v), TH) + rng.normal(0, 1) * np.array([5, 1, -5])
            g = -math.pi / 2 + rng.normal(0, 0.07)
            w = rng.uniform(4, 7.5)
            p.stroke(x, end, g, l, w, c, rng.normal(0, 0.08), (0.9, 0.5), 4)
            if t > 0.5:
                p.stroke(x + w * 0.5, end, g, l, 2.0, c * 0.5, 0, (0.9, 0.3), 3)
                p.blob(rng, x, end, w * 0.5, 2.5, c * 1.18 + 8)
        # shade under the course above, painted as strokes so that it stays ragged
    a = p.arr()
    yy = np.arange(n)[:, None] % rh
    wav = noise(rng, n, (3, 7)) * 4
    d = (yy - 16 + wav) % rh
    sh = np.clip(1 - d / 34, 0, 1) ** 1.3
    return a * (1 - 0.58 * sh[..., None])


def t_roof_wood(rng, n):
    """Split shingles in staggered rows, lower edge down."""
    p = Paint(np.zeros((n, n, 3)))
    rows = 4
    rh = n // rows
    for r in range(rows):
        y0 = r * rh
        ws = rng.uniform(52, 98, 7)
        ws *= n / ws.sum()
        x = rng.uniform(0, 70)
        tones = rng.normal(0, 0.07, 7)
        for w, dt in zip(ws, tones - (tones * ws).sum() / n):
            tone, warm = 0.46 + dt, rng.normal(-0.5, 0.6)
            drop = rng.uniform(-9, 5)
            grain(rng, n, x, w, tone, warm, 0, p, 1.1, y0, y0 + rh, 1.05)
            c = lambda v: ramp(np.array(np.clip(v, 0, 1)), WOOD) + warm * np.array([6, 1, -6])
            p.poly([(x + 2, y0), (x + 5.5, y0), (x + 5.5, y0 + rh), (x + 2, y0 + rh)], c(tone + 0.17))
            p.poly([(x + w - 3, y0), (x + w + 2, y0), (x + w + 2, y0 + rh), (x + w - 3, y0 + rh)], hexc("1d1713"))
            # butt edge: pale cut, then the black shadow line on the row under it
            yb = y0 + rh + drop
            sl = rng.uniform(-3, 3)
            p.poly([(x + 2, yb - 15 + sl), (x + w - 3, yb - 15 - sl), (x + w - 3, yb - 8 - sl), (x + 2, yb - 8 + sl)], c(tone + 0.22))
            p.poly([(x, yb - 8 + sl), (x + w, yb - 8 - sl), (x + w, y0 + rh + 1), (x, y0 + rh + 1)], hexc("1a1512"))
            x += w
    a = p.arr()
    yy = np.arange(n)[:, None] % rh
    a = a * (1 - 0.45 * np.clip(1 - yy / 26, 0, 1))[..., None]
    p = Paint(a)
    m = fbm(rng, n, 26, 3)
    for _ in range(600):
        x, y = rng.random(2) * n
        if m[int(y), int(x)] > 1.15:
            p.blob(rng, x, y, rng.uniform(3, 7), rng.uniform(2, 4), a[int(y), int(x)] * 0.35 + ramp(np.array(rng.uniform(0.3, 0.7)), GRASS) * 0.65, rough=0.4)
    return p.arr()


# ---------------------------------------------------------------- cut-outs
class Cut:
    """Colour and coverage painted together."""

    def __init__(self, n, back, wrap=(False, False)):
        self.c = Paint(np.zeros((n, n, 3)) + hexc(back), wrap)
        self.m = Paint(np.zeros((n, n)), wrap)

    def stroke(self, *a, **k):
        x, y, g, l, w, col = a[:6]
        self.m.stroke(x, y, g, l, w, 255, *a[6:], **k)
        return self.c.stroke(x, y, g, l, w, col, *a[6:], **k)

    def blob(self, rng, x, y, rx, ry, col, *a, **k):
        s = rng.integers(1 << 30)
        self.m.blob(np.random.default_rng(s), x, y, rx, ry, 255, *a, **k)
        self.c.blob(np.random.default_rng(s), x, y, rx, ry, col, *a, **k)

    def out(self, cover=0.42):
        m = self.m.arr()
        c = self.c.arr()
        n = len(m) // K
        mm = m.reshape(n, K, n, K).mean((1, 3)) / 255
        w = (m / 255)[..., None]
        cc = (c * w).reshape(n, K, n, K, 3).sum((1, 3)) / np.maximum(w.reshape(n, K, n, K, 1).sum((1, 3)), 1e-6)
        return cc, np.where(mm > cover, 255, 0)


def t_net_a(rng, n):
    q = Cut(n, "6f5d44", (True, True))
    step = n / 2  # wide meshes: the animal behind has to be seen
    for s in (1, -1):
        for i in range(2):
            for j in range(2):
                x, y = (i + 0.5) * step, j * step + (0 if s > 0 else 0)
                x0, y0 = i * step, j * step
                if s < 0:
                    x0 += step
                g = math.atan2(1, s)
                L = step * math.sqrt(2)
                for w, c, o in ((9, "3f3324", 1.0), (6.5, "8a7352", -0.6), (2.6, "b59d77", -2.0)):
                    q.stroke(x0 + o * 0.5, y0 + o, g, L, w, hexc(c), s * 0.0, (1, 1), 3)
                for k in range(10):
                    t = (k + 0.5) / 10 * L
                    q.c.stroke(x0 + math.cos(g) * t, y0 + math.sin(g) * t, g - 0.9, 8, 2.2, hexc("5a4932"))
    for i in range(2):
        for j in range(2):
            x, y = i * step, j * step
            q.blob(rng, x + 1, y + 1.5, 10, 10, hexc("46382a"), rough=0.06)
            q.blob(rng, x, y, 8, 7.5, hexc("927a58"), rough=0.1)
            q.blob(rng, x - 2, y - 2.5, 3.6, 3, hexc("c6ae86"), rough=0.1)
    return q.out()


def t_grass_tuft_a(rng, n):
    q = Cut(n, "4a5030")
    T = ["30361f", "4a512c", "666b3b", "83854d", "a09c62", "bdb37c"]
    for i in range(66):
        t = i / 66
        x = n / 2 + rng.normal(0, 24)
        g = -math.pi / 2 + (x - n / 2) * 0.011 + rng.normal(0, 0.24)
        l = rng.uniform(0.42, 0.95) * n * (1 - 0.45 * abs(g + math.pi / 2))
        c = ramp(np.array(np.clip(0.12 + 0.62 * t + rng.normal(0, 0.1), 0, 1)), T)
        if rng.random() < 0.18:
            c = c * 0.4 + hexc("b7a470") * 0.6 * (0.6 + 0.5 * t)
        w, b = rng.uniform(7, 11), (g + math.pi / 2) * 0.9 + rng.normal(0, 0.3)
        q.stroke(x, n + 2, g, l, w, c, b, (0.9, 0.18), 8)
        q.c.stroke(x - 1.5, n + 2, g, l * 0.9, w * 0.32, c * 1.2 + 8, b, (0.9, 0.1), 8)
    for i in range(6):
        x = n / 2 + rng.normal(0, 18)
        g = -math.pi / 2 + rng.normal(0, 0.28)
        ex, ey = q.stroke(x, n, g, rng.uniform(0.7, 0.9) * n, 4.8, hexc("8f8654"), rng.normal(0, 0.25), (1, 0.9), 8)
        q.blob(rng, ex, ey + 8, 5.5, 13, hexc("a8935e"), g + math.pi / 2)
        q.blob(rng, ex - 1.5, ey + 5, 2.5, 8, hexc("d0bd86"), g + math.pi / 2)
    return q.out(0.36)


def t_leaves_a(rng, n):
    """Pine bough: starts at the top middle, hangs and spreads downward."""
    q = Cut(n, "26352c")
    PI = ["141f1b", "20302a", "2f4438", "436049", "5d7a59", "7d9670"]
    twigs = []
    main = [(n / 2 + 10 * math.sin(t * 3), 6 + t * (n - 70)) for t in np.linspace(0, 1, 24)]
    for i, (x, y) in enumerate(main):
        if i < 1:
            continue
        t = i / 23
        for s in (-1, 1):
            g = math.pi / 2 - s * (1.30 - 0.75 * t) + rng.normal(0, 0.07)
            l = n * (0.50 - 0.36 * t) * rng.uniform(0.85, 1.08) * (0.55 + 0.45 * min(1, i / 5))
            twigs.append((x, y, g, l, s * 0.45, t))
    twigs.append((main[-1][0], main[-1][1], math.pi / 2, 50, 0, 1))
    order = rng.permutation(len(twigs))
    for rank, k in enumerate(order):
        x, y, g, l, b, t = twigs[k]
        lay = rank / len(twigs)
        q.stroke(x, y, g, l, 7, hexc("3d3026"), b, (1, 0.4), 8)
        m = int(l / 3.6)
        for j in range(m):
            u = j / m
            a = g + b * u
            px = x + math.cos(g + b * u / 2) * l * u
            py = y + math.sin(g + b * u / 2) * l * u
            for s in (-1, 1):
                v = np.clip(0.10 + 0.36 * lay + 0.25 * u + rng.normal(0, 0.10) + (0.14 if (s < 0) == (math.cos(g) > 0) else -0.04), 0, 1)
                q.stroke(px, py, a + s * rng.uniform(0.45, 0.85), rng.uniform(20, 31) * (1 - 0.35 * u), rng.uniform(4.0, 5.6), ramp(np.array(v), PI), -s * 0.3, (0.8, 0.15), 3)
    m = q.m.arr() > 127
    a = q.c.arr()
    for _ in range(150):  # light snow lying on the upper needles
        t = twigs[rng.integers(len(twigs))]
        u = rng.uniform(0.35, 0.95)
        x = t[0] + math.cos(t[2] + t[4] * u / 2) * t[3] * u + rng.normal(0, 5)
        y = t[1] + math.sin(t[2] + t[4] * u / 2) * t[3] * u - 4
        if 0 <= x < n and 0 <= y < n and m[int(y), int(x)] and rng.random() < 0.55:
            q.c.blob(rng, x, y + 3, rng.uniform(7, 13), 5, hexc("8fa3b8"), t[2], 0.35)
            q.c.blob(rng, x, y, rng.uniform(6, 11), 3.6, hexc("e6edf3"), t[2], 0.35)
    return q.out(0.40)


def t_flowers_a(rng, n):
    q = Cut(n, "55603a")
    for i in range(34):
        x = n / 2 + rng.normal(0, 44)
        g = -math.pi / 2 + rng.normal(0, 0.5)
        q.stroke(x, n + 2, g, rng.uniform(50, 120), rng.uniform(9, 15), ramp(np.array(rng.uniform(0.2, 0.75)), GRASS) * [0.9, 1.04, 0.95], rng.normal(0, 0.6), (0.5, 0.05), 6)
    heads = [(52, 74, "w"), (122, 42, "v"), (196, 82, "w"), (88, 124, "v"), (160, 128, "y"), (226, 134, "y"), (26, 142, "y")]
    for x, y, k in heads:
        b = n / 2 + (x - n / 2) * 0.55
        g = math.atan2(y - n, x - b)
        q.stroke(b, n, g, math.hypot(x - b, n - y), 6.5, hexc("566139"), 0, (1, 0.8), 6)
        big, cols = {"w": (23, ("a9b2bd", "dfe3e4", "f8f7f0")), "v": (21, ("57547f", "8280ad", "aaa9cd")), "y": (17, ("94742c", "cfa941", "ecd37a"))}[k]
        m = {"w": 6, "v": 5, "y": 5}[k]
        ph = rng.uniform(0, 6)
        for s, c, o in ((1.0, cols[0], 2.5), (0.92, cols[1], 0), (0.55, cols[2], -1)):
            for j in range(m):
                t = ph + j * 2 * math.pi / m
                q.blob(rng, x + math.cos(t) * big * 0.56, y + math.sin(t) * big * 0.5 + o, big * 0.54 * s, big * 0.34 * s, hexc(c), t, 0.08)
        q.blob(rng, x, y, big * 0.24, big * 0.22, hexc("c99a35" if k != "y" else "8c5f22"))
    return q.out(0.40)


def t_meadow_a(rng, n):
    """Two strips, foot at the bottom of each: above, low grass with daisies; below, taller stems, broad leaves and yellow heads."""
    q = Cut(n, "66753a")
    h = n // 2

    def clump(base, tall, count, lo, hi):
        for i in range(count):
            t = i / count
            x = n * (0.5 + 0.40 * (2 * rng.beta(1.3, 1.3) - 1))
            edge = 1 - abs(2 * x / n - 1) ** 2.2 * 0.6
            g = -math.pi / 2 + (x / n - 0.5) * 0.9 + rng.normal(0, 0.3)
            l = tall * edge * rng.uniform(0.45, 1.0)
            c = ramp(np.array(np.clip(lo + (hi - lo) * t + rng.normal(0, 0.1), 0, 1)), GRASS)
            q.stroke(x, base + 2, g, l, rng.uniform(7, 12), c, rng.normal(0, 0.5), (0.85, 0.1), 6)

    def head(x, y, size, k):
        rim, mid, top, eye = {"w": ("aeb7ae", "e8ebe4", "fbfaf2", "d0a53c"), "y": ("a8862c", "e0bd45", "f3dc7c", "a8702a")}[k]
        ph = rng.uniform(0, 6)
        for s, c, o in ((1.0, rim, 2), (0.9, mid, 0), (0.5, top, -1)):
            for j in range(5):
                t = ph + j * 2 * math.pi / 5
                q.blob(rng, x + math.cos(t) * size * 0.55, y + math.sin(t) * size * 0.45 + o, size * 0.5 * s, size * 0.36 * s, hexc(c), t, 0.08)
        q.blob(rng, x, y, size * 0.24, size * 0.2, hexc(eye))

    clump(h - 2, h * 0.62, 170, 0.15, 0.85)
    for _ in range(13):
        x, y = n * rng.uniform(0.12, 0.88), h * rng.uniform(0.18, 0.62)
        q.stroke(x + rng.normal(0, 6), h, -math.pi / 2, h - y, 5, hexc("75853b"), 0, (1, 0.8), 5)
        head(x, y, rng.uniform(15, 21), "w")
    lower = Cut(n, "66753a")
    q, upper = lower, q
    clump(n, h * 0.86, 150, 0.1, 0.75)
    for _ in range(16):  # broad leaves low down
        x = n * rng.uniform(0.14, 0.86)
        g = -math.pi / 2 + rng.normal(0, 0.9)
        c = ramp(np.array(rng.uniform(0.3, 0.8)), GRASS) * [0.86, 1.0, 1.0]
        ex, ey = q.stroke(x, n, g, rng.uniform(36, 72), 26, c, rng.normal(0, 0.4), (0.4, 0.05), 7)
        q.c.stroke(x, n, g, 40, 4, c * 1.2, 0, (0.6, 0.1), 5)
    for _ in range(8):
        x, y = n * rng.uniform(0.14, 0.86), h + h * rng.uniform(0.10, 0.45)
        q.stroke(x + rng.normal(0, 8), n, -math.pi / 2, n - y, 6, hexc("66753a"), 0, (1, 0.8), 5)
        head(x, y, rng.uniform(15, 20), "y")
    (c0, a0), (c1, a1) = upper.out(0.38), lower.out(0.38)
    k = h // K
    return np.concatenate([c0[:k], c1[k:]]), np.concatenate([a0[:k], a1[k:]])


def t_pine_a(rng, n):
    """A whole mountain pine from the side: foot at the bottom middle, drooping tiers, snow on the upper sides."""
    q = Cut(n, "22302b")
    PI = ["111a19", "1b2a28", "283c37", "385048", "4d6a5c", "6b8674"]
    q.c.poly([(n / 2 - 11, n), (n / 2 + 11, n), (n / 2 + 3, 20), (n / 2 - 3, 20)], hexc("3b2e26"))
    q.m.poly([(n / 2 - 11, n), (n / 2 + 11, n), (n / 2 + 3, 20), (n / 2 - 3, 20)], 255)
    for k in range(7):
        q.c.stroke(n / 2 - 8 + k * 2.6, n, -math.pi / 2, 60, 2.2, hexc("6a5646" if k < 3 else "261d18"))
    tiers = 11
    for i in range(tiers - 1, -1, -1):  # from the foot to the top, each tier over the one below
        t = i / (tiers - 1)
        y = 26 + (n - 128) * t ** 0.92
        half = (16 + 196 * t ** 0.86) * rng.uniform(0.80, 1.10)
        m = int(7 + 11 * t)
        tips = np.linspace(-1, 1, m) + rng.normal(0, 0.05, m)
        for u in sorted(tips, key=lambda v: -abs(v)):  # side boughs first, the ones facing us last
            l = half * (0.52 + 0.48 * abs(u)) * rng.uniform(0.82, 1.12)
            g = math.pi / 2 - u * (1.30 - 0.10 * t)
            x0, y0 = n / 2 + u * 3, y + rng.normal(0, 5)
            b = 0.38 * np.sign(u) * abs(u)
            lit = 0.30 - 0.16 * u + 0.10 * (1 - abs(u)) + rng.normal(0, 0.05)
            k = max(4, int(l / 6))
            snowy = rng.random() < 0.30 - 0.20 * u
            for j in range(k + 1):
                f = j / k
                a = g + b * f
                px, py = x0 + math.cos(g + b * f / 2) * l * f, y0 + math.sin(g + b * f / 2) * l * f
                for s in (-1, 1, 0):
                    v = np.clip(lit - 0.26 + 0.48 * f + rng.normal(0, 0.07), 0, 1)
                    q.stroke(px, py, a + s * rng.uniform(0.45, 0.8), rng.uniform(15, 25) * (1 - 0.3 * f), rng.uniform(5, 7.5), ramp(np.array(v), PI), 0, (0.9, 0.15), 3)
                if snowy and 0.3 < f < 0.9:
                    w = rng.uniform(5, 9)
                    q.c.blob(rng, px, py + 2, w * 1.1, 5, hexc("8ba0b6"), a, 0.3)
                    q.c.blob(rng, px - 1, py - 1.5, w, 3.8, hexc("e4ebf2"), a, 0.3)
    q.stroke(n / 2, 34, -math.pi / 2, 30, 8, ramp(np.array(0.5), PI), 0, (1, 0.2))
    return q.out(0.40)


def t_bush_a(rng, n):
    """Low bush, foot at the bottom: small olive leaves in lit heaps, a few red berries."""
    q = Cut(n, "343a22")
    BU = ["242a19", "39421f", "515a2d", "6d743d", "8c9053", "aaa96f"]
    for _ in range(11):
        q.stroke(n / 2 + rng.normal(0, 12), n, -math.pi / 2 + rng.normal(0, 0.65), rng.uniform(70, 130), 8, hexc("46382a"), rng.normal(0, 0.3), (1, 0.4))
    heaps = [(0.47, 0.46, 0.25), (0.50, 0.84, 0.22), (0.20, 0.80, 0.17), (0.80, 0.82, 0.17), (0.30, 0.60, 0.20), (0.69, 0.56, 0.21), (0.52, 0.70, 0.22)]
    for hx, hy, hr in heaps:
        for i in range(210):
            t = i / 210
            g, d = rng.uniform(0, 6.28), math.sqrt(rng.random())
            x, y = (hx + hr * d * math.cos(g)) * n, (hy + hr * 0.85 * d * math.sin(g)) * n
            if y > n - 3:
                continue
            v = np.clip(0.34 + 0.20 * t - 0.26 * d * (math.sin(g) * 0.75 + math.cos(g) * 0.5) + rng.normal(0, 0.09), 0, 1)
            a = rng.uniform(0, 6.28)
            q.blob(rng, x, y, rng.uniform(6.5, 9.5), rng.uniform(3.6, 5), ramp(np.array(v), BU), a, 0.1, 7)
    m = q.m.arr() > 127
    for _ in range(17):
        x, y = rng.uniform(0.14, 0.86) * n, rng.uniform(0.22, 0.8) * n
        if m[int(y), int(x)]:
            q.c.blob(rng, x + 1, y + 1.5, 5.6, 5.6, hexc("3a1714"), rough=0.05)
            q.c.blob(rng, x, y, 4.8, 4.8, hexc("a33227"), rough=0.05)
            q.c.blob(rng, x - 1.3, y - 1.4, 1.9, 1.9, hexc("e09a80"), rough=0.05)
    return q.out(0.42)


# ---------------------------------------------------------------- water, sky, small pieces
def t_water_t(rng, n):
    h = noise(rng, n, (9, 22)) + 0.6 * noise(rng, n, (5, 13))
    v = 0.45 + 0.13 * h
    a = ramp(v, ["2c4a52", "3f656b", "568086", "7ba2a5", "a9c6c8"])
    al = 206 + 7 * h
    p, m = Paint(a), Paint(al)
    for _ in range(46):
        x, y = rng.random(2) * n
        l, w, b, g = rng.uniform(22, 70), rng.uniform(4, 7), rng.normal(0, 0.5), rng.normal(0, 0.12)
        up = rng.random() < 0.6
        p.stroke(x, y, g, l, w, hexc("d3e4e6") if up else hexc("2f5058"), b)
        m.stroke(x, y, g, l, w, 230 if up else 194, b)
    al = m.arr()
    k = len(al) // K
    return p.arr(), al.reshape(k, K, k, K).mean((1, 3))


def t_sky(rng, n):
    """Horizon at the bottom, wraps round sideways. Cold clear blue, lit cloud banks."""
    y = np.linspace(0, 1, n)[:, None] * np.ones((1, n))
    a = ramp(y ** 0.9, ["4f78ae", "6590c0", "83a9cf", "a8c4dc", "cbdae5", "e2e6e6"])

    def clouds(cy, band, size, seed, thr, op):
        r = np.random.default_rng(seed)
        big = np.zeros((n, n))
        for i in range(size[2]):  # heaps of round lobes on a flat base
            x0, yb = r.random() * n, (cy + r.normal(0, band)) * n
            wd = r.uniform(*size[:2]) * n
            yy, xx = np.mgrid[0:n, 0:n]
            for j in range(26):
                u = r.normal(0, 0.42)
                rad = wd * 0.22 * (1 - min(0.8, abs(u))) * r.uniform(0.6, 1.25)
                dx = (xx - x0 - u * wd + n / 2) % n - n / 2
                dy = yy - yb + rad * r.uniform(0.2, 1.1)
                big = np.maximum(big, np.clip(1 - (dx * dx + (dy * 1.5) ** 2) / rad ** 2, 0, 1) ** 0.5 * rad)
        big = big + 3.2 * fbm(r, n, 13, 4, 0.6) * (big > 0)
        m = sstep(thr, thr + 9, big)[..., None] * op
        g = light(ndimage.gaussian_filter(big, 2.2, mode=("nearest", "wrap")), 0.8)
        c = ramp(0.68 + 0.62 * g, ["8ea2bd", "aebccf", "cfd7e0", "ebedee", "fdfbf5"])
        return m, c

    for args in ((0.80, 0.03, (0.18, 0.36, 9), 31, 2, 0.75), (0.55, 0.05, (0.24, 0.42, 4), 12, 3, 0.92), (0.24, 0.05, (0.30, 0.48, 2), 57, 4, 0.95)):
        m, c = clouds(*args)
        a = a * (1 - m) + c * m
    st = repaint(a, rng, 3600, 26, 7, 0.0, 2.2, (True, False), 0.3)
    p = Paint(st, (True, False))
    for _ in range(50):  # thin high streaks
        x, yy = rng.random() * n, rng.uniform(0.02, 0.5) * n
        p.stroke(x, yy, rng.normal(-0.08, 0.05), rng.uniform(30, 120), rng.uniform(2, 4), st[int(yy), int(x)] * 0.75 + 255 * 0.25, 0.1)
    return p.arr()


def t_mountains_a(rng, n):
    """Two far ridges with snow; wraps sideways, clear above, haze at the foot."""
    yy, xx = np.mgrid[0:n, 0:n].astype(float)

    def ridge(seed, base, amp, peaks):
        r = np.random.default_rng(seed)
        h = np.zeros(n)
        x = np.arange(n)
        for i in range(peaks):
            c, w, k = (i + r.uniform(0.2, 0.8)) * n / peaks, r.uniform(0.9, 1.5) * n / peaks, r.uniform(0.45, 1)
            d = np.abs((x - c + n / 2) % n - n / 2)
            h = np.maximum(h, k * np.clip(1 - d / w, 0, 1) ** 1.15)
        j = sum(noise(r, n, s)[0] * g for s, g in ((14, 0.05), (6, 0.028), (2.5, 0.014)))
        return base - (h + j) * amp

    a = np.zeros((n, n, 3)) + hexc("9fb4c9")
    mask = np.zeros((n, n), bool)
    for seed, base, amp, peaks, rock, haze in ((21, 0.56 * n, 0.34 * n, 4, ("5f7896", "8097b2", "a0b3c8"), 0.34), (8, 0.74 * n, 0.36 * n, 3, ("3d4f63", "5a6c80", "7d8c9c"), 0.0)):
        top = ridge(seed, base, amp, peaks)
        depth = yy - top[None]
        r = np.random.default_rng(seed + 100)
        c = Cells(r, n, 46, (1, 2.2), 1, 10, 14)
        # spurs run down from the crest: slant each side of the peaks
        side = np.sign(ndimage.gaussian_filter1d(np.gradient(top), 9, mode="wrap"))[None] * 1.0
        k = r.normal(0, 1, 46)
        f = np.sin((xx + side * depth * 0.55) / n * 2 * np.pi * 9 + 1.6 * noise(r, n, 18)) + 0.6 * c.each(k)
        lit = f - side * 0.5 > 0.1
        col = np.where(lit[..., None], hexc(rock[2]), hexc(rock[0]))
        col = np.where((np.abs(f - side * 0.5 - 0.1) < 0.35)[..., None], hexc(rock[1]), col)
        line = 0.20 * n + 20 * noise(r, n, (20, 10)) + 14 * f
        sn = depth < line
        snow = np.where(lit[..., None], hexc("eff3f6"), hexc("a3b5cd"))
        col = np.where(sn[..., None], snow, col)
        m = depth > 0
        col = col * (1 - haze) + hexc("c3d2df") * haze
        col = repaint(col, r, 2600, 16, 5, 1.1, 4, (True, False))
        fog = sstep(0.55 * n, 1.0 * n, yy)[..., None] * 0.8
        col = col * (1 - fog) + hexc("c9d5de") * fog
        a = np.where(m[..., None], col, a)
        mask |= m
    w = mask[..., None].astype(float)
    k = n // K
    cov = w.reshape(k, K, k, K).mean((1, 3))
    c = (a * w).reshape(k, K, k, K, 3).sum((1, 3)) / np.maximum(w.reshape(k, K, k, K, 1).sum((1, 3)), 1e-6)
    return c, np.where(cov > 0.5, 255, 0)


def t_mushroom(rng, n):
    """Cap seen from above, filling the whole square: dark crown, pale frilled rim, scales round the middle."""
    yy, xx = np.mgrid[0:n, 0:n] - n / 2 + 0.5
    th, R = np.arctan2(yy, xx), np.hypot(xx, yy) / (n / 2)
    wob = sum(rng.uniform(0.01, 0.025) * np.cos(k * th + rng.uniform(0, 6.28)) for k in (3, 5, 8, 13))
    r = R * (1 + wob)
    lit = -(np.cos(th) * LIGHT[0] * -1 + np.sin(th) * LIGHT[1] * -1) * np.clip(R, 0, 1)
    v = 0.40 + 0.22 * np.clip(r, 0, 1) ** 2 + 0.16 * lit + 0.035 * np.cos(th * 30) * r
    a = ramp(v, ["3f2319", "653a28", "8b5637", "ad7a50", "cba275"])
    a = repaint(a, rng, 1200, 17, 5, th, 7, (False, False), 0.2)
    p = Paint(a, (False, False))
    for i in range(44):
        g, q = rng.uniform(0, 6.28), 0.12 + 0.72 * math.sqrt(rng.random())
        x, y, s = n / 2 * (1 + q * math.cos(g)), n / 2 * (1 + q * math.sin(g)), rng.uniform(4, 9) * (1.1 - 0.4 * q)
        p.blob(rng, x + 1.5, y + 2.5, s, s * 0.7, hexc("4c2b1f"), g + 1.57)
        p.blob(rng, x, y, s, s * 0.7, hexc("cdb795"), g + 1.57)
        p.blob(rng, x - 1, y - 1.2, s * 0.5, s * 0.32, hexc("e9dcc0"), g + 1.57)
    a = p.arr()
    a = np.where((r > 0.90)[..., None], ramp(0.55 + 0.25 * np.cos(th * 40) + 0.3 * lit, ["8e7455", "b79c78", "dac7a4"]), a)
    return np.where((R > 1.02)[..., None], hexc("7b6448"), a)


# ---------------------------------------------------------------- edges: a strip, inside at the top, nothing at the bottom, repeats along u
def edge_strip(rng, field, rim, cut, crumbs, soft):
    """field: the ground's own paint (n x n); cut / crumbs: marks that eat the edge, marks that spill over it. Gives n/2 rows."""
    n = len(field)
    h = n // 2
    a = field[:h].copy()
    line = h * (0.50 + 0.07 * noise(rng, n, 26)[0] + 0.035 * noise(rng, n, 9)[0])
    yy = np.mgrid[0:h, 0:n][0]
    m = Paint(np.where(yy < line, 255.0, 0.0), (True, False))
    c = Paint(a, (True, False))
    for kind, marks in ((255, crumbs), (0, cut)):
        for _ in range(marks["count"]):
            x = rng.random() * n
            y = line[int(x)] + rng.normal(marks["at"], marks["spread"]) * h
            if marks.get("blade"):
                m.stroke(x, y, -math.pi / 2 + rng.normal(0, 0.4), rng.uniform(0.6, 1.3) * marks["size"], marks["size"] * 0.17, kind, rng.normal(0, 0.5), (0.8, 0.05), 4)
            else:
                r = marks["size"] * rng.uniform(0.4, 1.2)
                s = rng.integers(1 << 30)
                m.blob(np.random.default_rng(s), x, y, r * 1.5, r * 0.8, kind, 0, 0.3, 9)
                if kind and rng.random() < 0.5:
                    c.blob(np.random.default_rng(s), x, y, r * 1.5, r * 0.8, field[int(y) % h, int(x)] * rng.uniform(0.85, 1.1), 0, 0.3, 9)
    mask = m.arr() / 255
    near = ndimage.gaussian_filter(mask, 11, mode=("nearest", "wrap"))
    a = c.arr()
    k = (np.clip(1 - near, 0, 0.5) * 2)[..., None]  # the rim, painted only where there is something
    a = a * (1 - rim[1] * k) + rim[0] * rim[1] * k
    al = ndimage.gaussian_filter(mask, soft, mode=("nearest", "wrap"))
    al[:10], al[-10:] = 1, 0
    keep = ndimage.gaussian_filter(mask[..., None] * a, (6, 6, 0), mode=("nearest", "wrap", "nearest")) / np.maximum(ndimage.gaussian_filter(mask, 6, mode=("nearest", "wrap")), 1e-3)[..., None]
    a = np.where(mask[..., None] > 0.5, a, np.where(near[..., None] > 0.02, keep, a.mean((0, 1))))
    return a, al.reshape(h // K, K, n // K, K).mean((1, 3)) * 255


def same(name, n):
    """The very picture painted for another texture, before its reduction."""
    return globals()["t_" + name](np.random.default_rng(zlib.crc32(name.encode())), n)


def t_path_edge_t(rng, n):
    return edge_strip(rng, same("path", n), (hexc("4f4636"), 0.35), {"count": 520, "at": 0.10, "spread": 0.10, "size": 34, "blade": True},
                      {"count": 130, "at": 0.06, "spread": 0.13, "size": 8}, 3.5)


def t_sand_edge_t(rng, n):
    return edge_strip(rng, same("sand", n), (hexc("7d6f57"), 0.35), {"count": 260, "at": 0.10, "spread": 0.10, "size": 30, "blade": True},
                      {"count": 170, "at": 0.05, "spread": 0.14, "size": 9}, 3.5)


def t_snow_edge_t(rng, n):
    return edge_strip(rng, same("snow", n), (hexc("9fb0c9"), 0.55), {"count": 120, "at": 0.02, "spread": 0.07, "size": 24, "blade": True},
                      {"count": 110, "at": 0.05, "spread": 0.10, "size": 13}, 4.0)


def t_snow_roof_a(rng, n):
    """Snow left on a roof slope: lies along the ridge (top of the picture), thins out downward, with a thick shaded lip."""
    h = n // 2
    a = same("snow", n)[:h]
    x = np.arange(n) / n
    low = 0.56 + 0.13 * noise(rng, n, 46)[0] + 0.07 * noise(rng, n, 15)[0]
    low = low * sstep(0.0, 0.10, x) * sstep(1.0, 0.90, x) + 0.02
    bare = rng.uniform(0.35, 0.65)  # the sun has eaten one place
    low = np.clip(low * (1 - 0.55 * np.exp(-((x - bare) / 0.09) ** 2)), 0, 0.93)
    yy = np.mgrid[0:h, 0:n][0] / h
    m = Paint(np.where(yy < low, 255.0, 0.0), F)
    for _ in range(14):
        cx = rng.uniform(0.08, 0.92)
        r = rng.uniform(5, 12)
        m.blob(rng, cx * n, (low[int(cx * n)] + rng.uniform(0.03, 0.12)) * h, r * 1.5, r * 0.8, 255)
    mask = m.arr() > 127
    lip = mask & ~np.roll(mask, -15, 0)
    lip2 = mask & ~np.roll(mask, -6, 0)
    a = np.where(lip[..., None], a * 0.45 + hexc("a9b9d1") * 0.55, a)
    a = np.where(lip2[..., None], hexc("7f91ae"), a)
    al = mask.reshape(h // K, K, n // K, K).mean((1, 3))
    a = np.where(mask[..., None], a, a[mask].mean(0))
    return a, np.where(al > 0.45, 255, 0)



T, U, F = (True, True), (True, False), (False, False)
# name: (size, colours, wraps (u, v), dither, sharpening)
LIST = {
    "grass": (128, 16, T), "path": (128, 16, T), "mud": (128, 16, T), "sand": (128, 16, T),
    "straw": (128, 16, T), "snow": (128, 16, T), "rock": (128, 16, T), "cliff": (128, 256, T), "cliff_snow": (128, 256, U),
    "stonewall": (128, 16, T), "wood_planks": (128, 16, T), "wood_log": (128, 16, T), "wood_end": (64, 16, F),
    "wicker": (128, 16, T), "rope": (64, 16, T), "iron": (64, 16, T), "thatch": (128, 16, T), "roof_wood": (128, 16, T),
    "net_a": (64, 16, T), "grass_tuft_a": (64, 16, F), "leaves_a": (128, 256, F), "flowers_a": (64, 16, F), "hay": (128, 16, T),
    "water_t": (64, 16, T), "mushroom": (64, 16, F), "sky": (128, 256, U), "mountains_a": (128, 256, U),
    "pine_a": (128, 16, F), "bush_a": (64, 16, F),
    # half as high as wide
    "path_edge_t": (128, 16, U), "sand_edge_t": (128, 16, U), "snow_edge_t": (128, 16, U), "snow_roof_a": (128, 16, F),
    "meadow_a": (128, 16, F),  # two strips of wild plants, one over the other
}


def tmh_bytes(size, colours, name=""):
    return size * size // (2 if "edge" in name or "roof_a" in name else 1) // (2 if colours == 16 else 1) + colours * 4 + 48


# last hand on the colours: (what is left of the saturation, gain, tint).  Weathered grey wood, pale straw: a cold country, little colour but the grass.
GRADE = {"grass": (0.52, 1.04, "ffffff"), "meadow_a": (0.64, 1.12, "ffffff"), "path": (0.80, 1.02, "fffaf4"), "wood_planks": (0.42, 1.12, "fbfcff"), "wood_log": (0.42, 1.14, "fbfcff"), "wood_end": (0.55, 1.15, "ffffff"), "roof_wood": (0.38, 1.08, "f6faff"), "wicker": (0.62, 1.12, "ffffff"),
         "thatch": (0.66, 1.15, "ffffff"), "rope": (0.7, 1.0, "ffffff"), "hay": (0.8, 1.12, "ffffff"), "straw": (0.75, 1.08, "ffffff"), "net_a": (0.6, 1.1, "ffffff"), "mud": (0.75, 1.2, "ffffff"),
         "leaves_a": (0.8, 1.18, "ffffff"), "pine_a": (0.85, 1.22, "ffffff"), "bush_a": (0.9, 1.15, "ffffff"), "stonewall": (0.7, 1.12, "f6faff"), "sand": (0.85, 1.05, "ffffff")}


def graded(name, a):
    keep, gain, tint = GRADE.get(name.replace("_edge_t", ""), (1, 1, "ffffff"))
    lum = a @ np.array([0.299, 0.587, 0.114])
    return np.clip((lum[..., None] + (a - lum[..., None]) * keep) * gain * hexc(tint) / 255, 0, 255)


def make(name):
    size, colours, wrap = LIST[name]
    rng = np.random.default_rng(zlib.crc32(name.encode()))
    out = globals()["t_" + name](rng, size * K)
    alpha = None
    if isinstance(out, tuple):
        a, alpha = out
        if a.shape[1] != size:
            a = reduce(a, 0.4, wrap)
    else:
        a = reduce(out, 0.15 if name == "sky" else 0.55, wrap)
    a = graded(name, a)
    return quantise(a, colours, 0.5 if colours == 16 else 0.9, alpha)


def work(job):
    name, outs = job
    im = make(name)
    for d in outs:
        kw = {"transparency": im.info["transparency"]} if "transparency" in im.info else {}
        im.save(os.path.join(d, name + ".png"), optimize=True, **kw)
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", action="append", help="folder for the PNG files (may be repeated); default: beside this script")
    ap.add_argument("--only", help="names, separated by commas")
    o = ap.parse_args()
    outs = o.out or [os.path.dirname(os.path.abspath(__file__))]
    for d in outs:
        os.makedirs(d, exist_ok=True)
    names = o.only.split(",") if o.only else list(LIST)
    with ProcessPoolExecutor(min(6, os.cpu_count())) as ex:
        for n in ex.map(work, [(n, outs) for n in names]):
            print(n, LIST[n][0], LIST[n][1])
    print("TMH total", sum(tmh_bytes(*v[:2], k) for k, v in LIST.items()), "bytes,", len(LIST), "textures")


if __name__ == "__main__":
    main()
