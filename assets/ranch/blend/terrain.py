# Terrain of the ranch: valley, cliffs, paths, pond, terraces, vegetation, sky, far mountains and collision.
# Original work, everything is generated here from layout.json.  Run:
#   venv/bin/python assets/ranch/blend/terrain.py <layout.json> <pen outlines json> <textures folder> <out terrain.glb>
# Internally everything is in game coordinates (x, y up, z); Blender gets (x, -z, y).
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import delaunay_2d_cdt
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

LAYOUT, PENS, TEXTURES, OUT = sys.argv[1:5]
L = json.load(open(LAYOUT))
PEN = {k: Polygon(v) for k, v in json.load(open(PENS)).items()}
RNG = np.random.default_rng(1207)
TILE = {"grass": 420, "grass_dirt": 420, "path": 380, "mud": 400, "sand": 400, "straw": 300, "snow": 420, "rock": 300, "cliff": 720, "stonewall": 190}


# ------------------------------------------------------------------ noise
_T = np.random.default_rng(77).random((256, 256))


def noise(x, z):
    """Smooth value noise in -1..1, period 256."""
    xi, zi = math.floor(x), math.floor(z)
    fx, fz = x - xi, z - zi
    fx, fz = fx * fx * (3 - 2 * fx), fz * fz * (3 - 2 * fz)
    a, b = _T[xi & 255, zi & 255], _T[(xi + 1) & 255, zi & 255]
    c, d = _T[xi & 255, (zi + 1) & 255], _T[(xi + 1) & 255, (zi + 1) & 255]
    return 2 * ((a + (b - a) * fx) * (1 - fz) + (c + (d - c) * fx) * fz) - 1


def fbm(x, z, size):
    return 0.6 * noise(x / size, z / size) + 0.28 * noise(x / size * 2.1 + 31, z / size * 2.1) + 0.12 * noise(x / size * 4.3, z / size * 4.3 + 57)


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def clamp(t):
    return min(1.0, max(0.0, t))


def lerp(a, b, t):
    return a + (b - a) * t


# ------------------------------------------------------------------ plan
def curve(pts, wob=35):
    """Path polyline softened with a little wander, ends untouched."""
    line = LineString(pts)
    n = max(2, round(line.length / 120))
    out = []
    for k in range(n + 1):
        p = line.interpolate(k / n, normalized=True)
        e = math.sin(math.pi * k / n)
        out.append((p.x + e * wob * noise(p.x / 400 + 9, p.y / 400), p.y + e * wob * noise(p.x / 400, p.y / 400 + 40)))
    return LineString(out)


PLAZA = Point(L["plaza"]["center"][0], L["plaza"]["center"][2])
CORRIDOR = LineString([(10000, 12400), (10000, 12950), (10060, 13350), (10330, 13750), (10850, 13980), (11300, 14000)])
paths = []
for i, p in enumerate(L["paths"]):
    pts = [(p[k], p[k + 1]) for k in range(0, len(p), 2)]
    wide = 135 if i == 0 or i == 3 else 62 if i == len(L["paths"]) - 1 else 95
    paths.append(curve(pts).buffer(wide, quad_segs=3))
paths.append(CORRIDOR.buffer(135, quad_segs=3))
PATH = unary_union(paths + [PLAZA.buffer(330)])
BROOK = LineString(L["brook"]["points"] + [[7600, 8370]])

# foot of the cliffs: a soft rectangle opened by the entrance corridor, at least 190 away from every pen
ring = []
for k in range(160):
    a = math.tau * k / 160
    c, s = math.cos(a), math.sin(a)
    r = (abs(c / 3200) ** 2.9 + abs(s / 2950) ** 2.9) ** (-1 / 2.9)
    r += 260 * noise(c * 2.3 + 5, s * 2.3 + 8) + 130 * noise(c * 6 + 50, s * 6)
    ring.append((10000 + r * c, 9960 + r * s))
VALLEY = unary_union([Polygon(ring)] + [PEN[k].buffer(190) for k in PEN] + [CORRIDOR.buffer(330)])
VALLEY = Polygon(VALLEY.buffer(140).buffer(-280).buffer(140).exterior)
ext = VALLEY.exterior
n = round(ext.length / 320)
at = [ext.length * (k + 0.28 * RNG.uniform(-1, 1)) / n for k in range(n)]
fall = ext.project(Point(BROOK.coords[0]))
at = sorted([a for a in at if abs(a - fall) > 170] + [fall - 75, fall + 75])
FOOT = []
for a in at:
    p = ext.interpolate(a)
    FOOT.append((p.x, p.y))
if Polygon(FOOT).exterior.is_ccw:  # walk so that the inside is on a known side
    FOOT.reverse()
    at.reverse()
VALLEY = Polygon(FOOT)
FALLCOL = min(range(len(FOOT)), key=lambda i: math.dist(((FOOT[i][0] + FOOT[(i + 1) % len(FOOT)][0]) / 2, (FOOT[i][1] + FOOT[(i + 1) % len(FOOT)][1]) / 2), BROOK.coords[0]))
FLAT = unary_union([PEN["round"], PEN["hex"], PEN["long"], PEN["aviary"], PLAZA.buffer(520), Point(9560, 10300).buffer(260)])
EDGE = VALLEY.exterior


# ------------------------------------------------------------------ heights
def step1(z):
    return 11680 + 42 * noise(z / 170, 3.3) - 6, 18 + 290 * math.exp(-(((z - 8700) / 170) ** 4))


def step2(z):
    return 12130 + 46 * noise(z / 150, 8.1), 18 + 290 * math.exp(-(((z - 8180) / 170) ** 4))


def envelope(z):
    return 1 - smooth((z - 9170) / 560)


def pond_depth(x, z):
    """Distance inside the pond's fence, corrected at the jetty and at the gate."""
    p = Point(x, z)
    if not PEN["pond"].contains(p):
        return 0.0
    d = PEN["pond"].exterior.distance(p)
    d *= 1 + 1.3 * smooth(1 - math.dist((x, z), (7850, 8818)) / 330)
    return max(0.0, d - 90 * smooth(1 - math.dist((x, z), (8700, 8700)) / 330))


def brook_level(s):
    return lerp(26, -25, smooth(s / (BROOK.length - 190)))


def height(x, z):
    p = Point(x, z)
    flat = FLAT.distance(p)
    edge = EDGE.distance(p)
    onpath = PATH.distance(p)
    pen = min(flat, PEN["pond"].distance(p))
    free = smooth((pen - 130) / 220)
    h = free * (26 * fbm(x + 300, z, 620) + 7 * fbm(x, z, 190)) * (0.35 + 0.65 * smooth(onpath / 160))
    h += smooth((330 - edge) / 330) * (55 + 55 * fbm(x, z, 500)) * smooth((pen - 60) / 200) * smooth((onpath - 20) / 200)
    if onpath <= 0 and flat > 200:
        h -= 5
    e = envelope(z)
    a, wa = step1(z)
    b, wb = step2(z)
    h += e * (60 * smooth((x - a) / wa) + 70 * smooth((x - b) / wb))
    if PEN["hex"].contains(p):
        h -= 10 * smooth(1 - math.dist((x, z), (12000, 11000)) / 260)
    if (d := pond_depth(x, z)) > 30:
        h = -60 * smooth((d - 30) / 230)
    d = BROOK.distance(p)
    if d < 160:
        s = BROOK.project(p)
        h = lerp(min(h, brook_level(s) - 24), h, smooth((d - 45) / 110))
    return h


# ------------------------------------------------------------------ ground materials, painted one over the other
SNOW = [(7050, 9350, 230), (7120, 11900, 260), (7700, 12420, 210), (9350, 7150, 190), (10900, 7080, 230), (12950, 9800, 220), (12720, 12050, 250),
        (12450, 8750, 210), (12520, 7960, 170), (11860, 8260, 120), (11900, 8930, 110), (12800, 7500, 300),
        (10620, 12450, 120)]
LAYERS = ["grass", "grass_dirt", "path", "mud", "sand", "straw", "rock", "snow"]
P_IN = prep(PATH)


def weights(x, z):
    p = Point(x, z)
    nz = fbm(x, z, 170)
    w = dict.fromkeys(LAYERS, 0.0)
    w["grass"] = 1.0
    dpath = PATH.distance(p) if not P_IN.contains(p) else -PATH.exterior.distance(p)
    w["path"] = clamp(0.5 - (dpath + 26 * nz) / 75)
    dirt = 0.0
    dirt = max(dirt, clamp(2.2 * fbm(x + 900, z + 77, 480) - 1.3))
    for k in ("round", "long"):
        g = L["enclosures"][0 if k == "round" else 4]["gate"]
        dirt = max(dirt, clamp(1.5 - math.dist((x, z), (g[0], g[2])) / 190))
    q = PEN["long"]
    if q.contains(p):  # worn running track
        t = abs(q.exterior.distance(p) - 150)
        w["path"] = max(w["path"], clamp(1.25 - t / 70 + 0.5 * nz))
        dirt = clamp(1.6 - t / 110 + 0.6 * nz)
    if PEN["round"].contains(p):
        dirt = max(dirt, clamp(1.7 - math.dist((x, z), (8050, 10950)) / 170 + nz))
    w["grass_dirt"] = dirt

    def inside(name, soft=80, off=0):
        d = PEN[name].exterior.distance(p) * (1 if PEN[name].contains(p) else -1)
        return clamp(0.5 + (d - off + 30 * nz) / soft)
    w["mud"] = inside("hex", 90, 10)
    w["sand"] = max(inside("pond", 100, 10), 0.8 * clamp(1.4 - BROOK.distance(p) / 85))
    w["straw"] = inside("aviary", 70, 5)
    e = envelope(z)
    if e > 0.05 and x > 11500:
        rock = 0.0
        for (a, wd) in (step1(z), step2(z)):
            if wd < 120:
                out = max(a - x, x - a - wd, 0)
                rock = max(rock, clamp(1.15 - out / 75))
        if x > 11700:
            rock = max(rock, clamp(0.55 + 1.3 * fbm(x + 40, z, 260)))
        w["rock"] = rock * smooth(e * 2.2)
    s = max(clamp(0.5 + (r * (1 + 0.45 * fbm(x, z, 130)) - math.dist((x, z), (cx, cz))) / 90) for cx, cz, r in SNOW)
    e = EDGE.distance(p)
    w["rock"] = max(w["rock"], clamp(1.0 - e / 115 + 0.9 * nz) * (1 - w["sand"]) * clamp(dpath / 150))
    w["snow"] = s * (1 - clamp(w["path"] * 1.5)) * (1 if pond_depth(x, z) < 30 else 0)
    return w


# ------------------------------------------------------------------ mesh store
class Part:
    def __init__(self, name):
        self.name = name
        self.tris = []  # (material, 3 positions, 3 uv, 3 normals, 3 tints rgba, mode)


PARTS = {}


def tri(part, mat, p, uv, nrm, tint=None, mode="bake"):
    tint = tint or [(1, 1, 1, 1)] * 3
    cu = []  # whole tiles taken off, so that u and the file's v (1 - v) stay inside the +-1.9 window
    for k in (0, 1):
        m_ = sum(t[k] for t in uv) / 3 - k
        c_ = 2 * round(m_ / 2)
        cu.append(c_ if max(abs(t[k] - k - c_) for t in uv) < 1.85 else round(m_))
    uv = [(t[0] - cu[0], t[1] - cu[1]) for t in uv]
    PARTS.setdefault(part, Part(part)).tris.append((mat, [tuple(map(float, q)) for q in p], uv, nrm, tint, mode))


def face_normal(p):
    a, b, c = map(np.array, p)
    nn = np.cross(b - a, c - a)
    return nn / (np.linalg.norm(nn) + 1e-9)


def quad(part, mat, p, uv, nrm=None, tint=None, mode="bake"):
    for ix in ((0, 1, 2), (0, 2, 3)):
        q = [p[i] for i in ix]
        if np.linalg.norm(np.cross(np.subtract(q[1], q[0]), np.subtract(q[2], q[0]))) < 1:
            continue
        fn = tuple(face_normal(q))
        tri(part, mat, q, [uv[i] for i in ix], [nrm[i] for i in ix] if nrm else [fn] * 3, [tint[i] for i in ix] if tint else None, mode)


# ------------------------------------------------------------------ ground mesh
pts, hard = [], []
CELL = 100
buckets = {}


def add(x, z, gap):
    """Keep the point unless a neighbour is too near; gives its index or None."""
    if not (2000 < x < 18000) or not VALLEY.contains(Point(x, z)) or EDGE.distance(Point(x, z)) < min(gap, 90) * 0.7:
        return
    r = int(gap // CELL) + 1
    i, j = int(x // CELL), int(z // CELL)
    for a in range(i - r, i + r + 1):
        for b in range(j - r, j + r + 1):
            for k in buckets.get((a, b), ()):
                if math.dist(pts[k], (x, z)) < gap:
                    return
    buckets.setdefault((i, j), []).append(len(pts))
    pts.append((x, z))
    return len(pts) - 1


for p in FOOT:
    buckets.setdefault((int(p[0] // CELL), int(p[1] // CELL)), []).append(len(pts))
    pts.append(p)
hard = [(i, (i + 1) % len(FOOT)) for i in range(len(FOOT))]


def along(line, step, gap, wob=0):
    m = max(3, round(line.length / step))
    for k in range(m):
        q = line.interpolate((k + 0.5) / m, normalized=True)
        add(q.x + wob * RNG.uniform(-1, 1), q.y + wob * RNG.uniform(-1, 1), gap)


def rings(poly):
    for g in getattr(poly, "geoms", [poly]):
        yield g.exterior
        yield from g.interiors


for f in (step1, step2):  # foot and lip of the two stone steps
    last = (None, None)
    for z in range(6900, 9640, 165):
        a, w = f(z)
        now = add(a - 2, z, 14), add(a + w + 2, z, 14)
        hard += [(i, j) for i, j in zip(last, now) if i is not None and j is not None]
        last = now
for d, gap in ((0, 60), (52, 45), (-52, 45), (150, 70), (-150, 70)):
    along(BROOK if d == 0 else BROOK.parallel_offset(abs(d), "left" if d > 0 else "right"), 150, gap)
for d, step in ((-35, 310), (-130, 290), (-265, 400)):
    for r in rings(PEN["pond"].buffer(d)):
        along(r, step, 85, 8)
for r in rings(PATH.buffer(-28)):
    along(r, 330, 120, 14)
for r in rings(PATH.buffer(62)):
    along(r, 350, 130, 22)
for k in ("hex", "aviary"):
    for d in (-60, 45):
        for r in rings(PEN[k].buffer(d)):
            along(r, 340 if k == "hex" else 250, 110, 8)
for r in rings(PEN["long"].buffer(-150)):
    along(r, 250, 110, 12)
along(LineString([(9380, 7750), (10620, 7750)]), 250, 110, 12)
for cx, cz, r in SNOW:
    for d, m in ((0.5, 4), (1.15, 6)):
        for k in range(m):
            a = math.tau * (k + 0.5 * RNG.random()) / m
            add(cx + r * d * math.cos(a), cz + r * d * math.sin(a), 165)
for _ in range(14000):
    x, z = RNG.uniform(6500, 13500), RNG.uniform(6700, 14300)
    add(x, z, 335)

LONGEST = 470  # the console drops a whole triangle when a corner beside the camera leaves its 4096-pixel window: no long edge
for _ in range(12):
    vv, _, faces, *_ = delaunay_2d_cdt([Vector(p) for p in pts], hard, [], 1, 1e-3)
    edges = {tuple(sorted((f[i], f[i - 1]))) for f in faces for i in range(3)}
    long_ = sorted(((vv[i] - vv[j]).length, i, j) for i, j in edges)
    before = len(pts)
    for d, i, j in reversed(long_):
        if d > LONGEST:
            m_ = (vv[i] + vv[j]) / 2
            add(m_.x, m_.y, 150)
    if len(pts) == before:
        break
vv = [(v.x, v.y) for v in vv]
H = [height(*v) for v in vv]
W = [{k: w if k == "grass" else clamp((w - 0.16) / 0.68) for k, w in weights(*v).items()} for v in vv]
G = np.array([(x, h, z) for (x, z), h in zip(vv, H)])
GN = []
for (x, z) in vv:
    gx, gz = height(x + 25, z) - height(x - 25, z), height(x, z + 25) - height(x, z - 25)
    m = np.array([-gx / 50, 1, -gz / 50])
    GN.append(tuple(m / np.linalg.norm(m)))
GROUND = []
for f in faces:
    f = list(f)
    if face_normal(G[f])[1] < 0:
        f.reverse()
    if VALLEY.contains(Point(*np.mean([vv[i] for i in f], axis=0))):
        GROUND.append(tuple(f))


def ground_at(x, z):
    hit = GBVH.ray_cast(Vector((x, 3000, z)), Vector((0, -1, 0)))
    return hit[0].y if hit[0] else height(x, z)


GBVH = BVHTree.FromPolygons([tuple(p) for p in G], GROUND)


def tint_of(layer, x, z):
    a, b = fbm(x, z, 700), fbm(x + 500, z + 900, 260)
    if layer in ("grass", "grass_dirt"):
        c = np.array((0.97, 0.98, 0.93)) + a * np.array((0.14, 0.02, -0.08)) + b * 0.12
    elif layer == "path":
        c = np.array((1.0, 0.91, 0.78)) + b * 0.14
    elif layer == "snow":
        c = np.array((0.88, 0.94, 1.0))
    else:
        c = np.array((0.95, 0.93, 0.90)) + b * 0.14
    return tuple(np.clip(c, 0.3, 1))


def planar(layer, p, steep):
    t = TILE[layer]
    if steep:
        return [((q[2] + 0.4 * q[0]) / t, q[1] / t) for q in p]
    c, s = (0.97, 0.24) if layer in ("path", "mud", "rock") else (1, 0)
    return [((q[0] * c - q[2] * s) / t, -(q[0] * s + q[2] * c) / t) for q in p]


for f in GROUND:
    p = [tuple(G[i]) for i in f]
    steep = face_normal(p)[1] < 0.72
    nrm = [GN[i] for i in f]
    ws = [W[i] for i in f]
    base = max(k for k, l in enumerate(LAYERS) if min(w[l] for w in ws) > 0.985)
    for k in range(base, len(LAYERS)):
        l = LAYERS[k]
        al = [1.0 if k == base else w[l] for w in ws]
        if max(al) < 0.02:
            continue
        tt = [tint_of(l, q[0], q[2]) + (float(a),) for q, a in zip(p, al)]
        if steep and k == base and PEN["terraces"].buffer(70).contains(Point(*np.mean(p, axis=0)[0::2])):
            tri("static_ground", "stonewall", p, planar("stonewall", p, True), nrm, [(1, 0.98, 0.94, 1)] * 3)
            break
        tri("static_ground" if k == base else "water_a_fade", l, p, planar(l, p, steep), nrm, tt)

# ------------------------------------------------------------------ cliffs
N = len(FOOT)
HEIGHTS = [(0, 1350), (45, 1500), (80, 1050), (100, 1050), (135, 1500), (180, 1650), (215, 1150), (250, 620), (285, 540), (320, 900), (360, 1350)]


def cliff_height(x, z):
    a = math.degrees(math.atan2(z - 9960, x - 10000)) % 360
    for (a0, h0), (a1, h1) in zip(HEIGHTS, HEIGHTS[1:]):
        if a0 <= a <= a1:
            return lerp(h0, h1, smooth((a - a0) / (a1 - a0)))


rows, arc = [], 0.0
total = sum(math.dist(FOOT[i], FOOT[(i + 1) % N]) for i in range(N))
scale_u = round(total / TILE["cliff"]) / total
U = []
ledge = 0.5
for i, (x, z) in enumerate(FOOT):
    a, b = FOOT[i - 1], FOOT[(i + 1) % N]
    t = np.array((b[0] - a[0], b[1] - a[1]))
    t /= np.linalg.norm(t)
    o = np.array((t[1], -t[0]))
    if VALLEY.contains(Point(x + o[0] * 30, z + o[1] * 30)):
        o = -o
    g = ground_at(x - o[0] * 2, z - o[1] * 2) if False else height(x, z)
    top = cliff_height(x, z) * (1 + 0.15 * RNG.uniform(-1, 1) + 0.34 * fbm(x, z, 900))
    if CORRIDOR.distance(Point(x, z)) < 420:
        top = max(top, 800)
    crag = RNG.uniform(70, 175) if i % 3 == 1 else RNG.uniform(-10, 70)  # buttresses and recesses, never into the valley
    ledge = clamp(0.35 * ledge + 0.65 * RNG.uniform(-0.7, 1.5)) * 1.35
    if i in (FALLCOL, (FALLCOL + 1) % N):
        crag, ledge = -10, 0.3
    q = top * clamp(0.42 + 0.30 * fbm(x, z, 1000) + RNG.uniform(-0.025, 0.025))
    prof = [(0, g), (25 + crag * 0.5, g + 0.55 * q), (48 + crag, g + q), (65 + crag + 150 * ledge, g + q + 24 + 75 * ledge), (110 + crag + 150 * ledge, lerp(q, top, 0.55)),
            (190 + 150 * ledge + RNG.uniform(-30, 30), top), (560 + 150 * ledge, top + RNG.uniform(40, 170))]
    rows.append([(x + o[0] * d, y, z + o[1] * d) for d, y in prof])
    U.append(arc * scale_u)
    arc += math.dist((x, z), b)
U.append(arc * scale_u)
rows.append(rows[0])
CL = np.array(rows)
CNRM = np.zeros_like(CL)
CF = []
for i in range(N):
    for r in range(CL.shape[1] - 1):
        # foot walks clockwise or not: orientation is settled by looking from the valley
        c = [(i, r), (i + 1, r), (i + 1, r + 1), (i, r + 1)]
        fn = face_normal([CL[k] for k in c[:3]])
        inward = np.array((10000 - CL[i, r][0], 300, 10000 - CL[i, r][2]))
        CF.append((i, r, c))
flip = sum(1 if face_normal([CL[k] for k in c[:3]]) @ np.array((10000 - CL[i, r][0], 0, 10000 - CL[i, r][2])) < 0 else -1 for i, r, c in CF if r == 1) > 0
for i, r, c in CF:
    c = c[::-1] if flip else c
    fn = np.cross(CL[c[2]] - CL[c[0]], CL[c[3]] - CL[c[1]])
    fn /= np.linalg.norm(fn) + 1e-9
    for k in c:
        CNRM[k] += fn
CNRM[0] += CNRM[N]
CNRM[N] = CNRM[0]
CNRM /= np.linalg.norm(CNRM, axis=2, keepdims=True) + 1e-9
for i, r, c in CF:
    if r == 5 and CL[i, 5][1] > CL[i, 6][1] + 30:
        continue
    c = c[::-1] if flip else c
    p = [tuple(CL[k]) for k in c]
    span = CL[i, r + 1][1] - CL[i, r][1]
    snowy = fbm(CL[i, 3][0], CL[i, 3][2], 380) + 0.12 * (CL[i, 3][2] < 9500) > 0.05
    if r == 2:
        wide = np.linalg.norm(CL[i, 3] - CL[i, 2]) + np.linalg.norm(CL[i + 1, 3] - CL[i + 1, 2])
        level = face_normal(p[:3])[1] > 0.6 and face_normal([p[0], p[2], p[3]])[1] > 0.6
        snowy = snowy and level
        mat = "cliff" if wide < 150 or snowy or not level else "grass_dirt"
        uv = [(q[0] / 420, -q[2] / 420) for q in p] if mat != "cliff" else [(U[k[0]], (CL[k][1] + (30 if k[1] == 3 else 0)) / TILE["cliff"]) for k in c]
    elif r == 5:
        mat, uv = "snow", [(q[0] / 600, -q[2] / 600) for q in p]
    elif r == 4:
        mat = "cliff_snow"
        uv = [(U[k[0]], 0.02 if k[1] == 4 else 0.97) for k in c]
    else:
        mat, uv = "cliff", [(U[k[0]], CL[k][1] / TILE["cliff"]) for k in c]
    t = []
    for k in c:
        q = CL[k]
        v = 0.88 + 0.30 * fbm(q[0] + 0.3 * q[1], q[2] - 0.3 * q[1], 420)
        w_ = clamp(0.5 + 1.2 * fbm(q[0] - 700, q[2] + q[1], 1100))
        col = np.array((lerp(0.90, 1.0, w_), 0.98, lerp(1.0, 0.88, w_))) * v
        if k[1] == 0:
            col = col * np.array((0.80, 0.84, 0.72))  # damp, mossy foot
        if mat == "snow" or (mat == "cliff_snow" and k[1] == 5):
            col = np.array((0.88, 0.94, 1.0))
        t.append(tuple(np.clip(col, 0, 1)) + (1.0,))
    nr = [tuple(0.55 * CNRM[k] + 0.45 * face_normal(p[:3])) for k in c]
    quad("static_cliffs", mat, p, uv, nr, t)
    if r == 2 and snowy and wide >= 130:  # snow lying on the ledge, thinning out where the ledge narrows
        al = [clamp((np.linalg.norm(CL[k[0], 3] - CL[k[0], 2]) - 45) / 90) * (1.0 if k[1] == 3 else 0.55) for k in c]
        quad("water_a_fade", "snow", p, [(q[0] / 420, -q[2] / 420) for q in p], nr, [(0.88, 0.94, 1.0, float(a)) for a in al])
    if i == FALLCOL and r < 3:  # the brook falls along this column, on the very same triangles
        ys = [CL[k][1] / 260 for k in c]
        a = [(0.92, 0.97, 1, 0.95 if k[1] else 1.0) for k in c]
        if r < 3:
            quad("water_b_brook", "water_t", p, [(0.0 if k[0] == i else 0.55, y) for k, y in zip(c, ys)], [(0, 1, 0)] * 4, a, "water")


# ------------------------------------------------------------------ rocks
def boulder(x, z, r, hgt, seed, sink=0.25, snow=False, part="static_rocks", squash=1.0, count=15, rock="rock"):
    g = np.random.default_rng(seed)
    d = g.normal(size=(count, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    d = d * g.uniform(0.82, 1.1, (count, 1)) * np.array((r, hgt, r * squash))
    bm = bpy.data.meshes.new("h")
    import bmesh
    b = bmesh.new()
    for q in d:
        b.verts.new(q)
    res = bmesh.ops.convex_hull(b, input=b.verts)
    del res
    bmesh.ops.triangulate(b, faces=b.faces)
    base = ground_at(x, z) + hgt * (1 - 2 * sink)
    verts = {}
    tris = []
    for f in b.faces:
        p = [np.array(v.co) + (x, base, z) for v in f.verts]
        if face_normal(p) @ (np.mean(p, axis=0) - (x, base, z)) < 0:
            p.reverse()
        if max(q[1] - ground_at(q[0], q[2]) for q in p) < 2 or face_normal(p)[1] < -0.55:
            continue
        tris.append(p)
    b.free()
    bpy.data.meshes.remove(bm)
    for p in tris:
        fn = face_normal(p)
        nr = [tuple(0.6 * fn + 0.4 * (q - (x, base, z)) / np.linalg.norm(q - (x, base, z))) for q in p]
        top = snow and fn[1] > 0.56
        mat = "snow" if top else rock
        ax = np.argmax(abs(fn))
        t = TILE[mat]
        uv = [((q[2] if ax == 0 else q[0]) / t, (q[1] if ax != 1 else -q[2]) / t) for q in p]
        tt = [(0.80, 0.87, 0.96, 1) if top else tuple((0.93 if q[1] > base else 0.74) * np.array((1, 0.98, 0.94))) + (1.0,) for q in p]
        tri(part, mat, p, uv, nr, tt)
    SOLID.append((x, z, r * 0.92, hgt * 2 * (1 - sink)))


SOLID = []
ROCKS = [  # x, z, radius, half height, sink, snow
    (9410, 12730, 190, 230, .3, 1), (10610, 12790, 210, 270, .3, 1), (9370, 12380, 105, 80, .3, 0), (10700, 12420, 120, 90, .3, 0), (10820, 12270, 60, 42, .3, 0),
    (7080, 10150, 190, 180, .3, 1), (7330, 9960, 90, 62, .3, 0), (12960, 10080, 200, 210, .3, 1), (12700, 9880, 95, 66, .3, 0), (7150, 8330, 85, 60, .35, 0), (7210, 7900, 75, 55, .35, 1),
    (8900, 7230, 150, 130, .3, 1), (11150, 7170, 170, 150, .3, 1), (11330, 9480, 105, 75, .35, 0), (11600, 7720, 90, 70, .3, 0),
    (8950, 11960, 120, 90, .3, 1), (11050, 11900, 85, 60, .3, 0), (12650, 7700, 110, 90, .3, 1)]
for k, (x, z, r, h, s, sn) in enumerate(ROCKS):
    boulder(x, z, r, h, 400 + k, s, bool(sn), squash=0.8 + 0.05 * (k % 6), count=17 if r > 140 else 12)
for k, (x, z, r, h) in enumerate([(6900, 9150, 260, 420), (6880, 11050, 290, 520), (13100, 10950, 280, 470), (13080, 9050, 230, 380), (8150, 12700, 260, 430), (11900, 12600, 290, 520), (10250, 6960, 240, 300), (7560, 7230, 250, 330)]):
    q = EDGE.interpolate(EDGE.project(Point(x, z)))  # stacks and spurs leaning on the cliffs
    boulder(q.x, q.y, r, h, 700 + k, 0.2, False, squash=0.9, count=14, rock="cliff")


# ------------------------------------------------------------------ trees
def pine(x, z, h, seed, tiers=5, arms=5):
    g = np.random.default_rng(seed)
    y = ground_at(x, z) - 12
    r0, lean = h * 0.034, g.uniform(-0.03, 0.03, 2) * h
    top = np.array((x + lean[0], y + h, z + lean[1]))
    ring_ = [np.array((x + r0 * math.cos(a), y, z + r0 * math.sin(a))) for a in (math.tau * k / 5 for k in range(5))]
    for k in range(5):
        p = [ring_[(k + 1) % 5], ring_[k], lerp(ring_[k], top, 0.72)]
        nr = [tuple(np.append(0, 0)) for _ in p]
        nr = [((q[0] - x) / r0, 0.2, (q[2] - z) / r0) for q in (ring_[(k + 1) % 5], ring_[k], ring_[k])]
        tri("static_trees", "wood_log", p, [(k * 0.3, 0), (k * 0.3 + 0.3, 0), (k * 0.3 + 0.15, 1.8)], nr, [(0.72, 0.66, 0.6, 1)] * 3)
    for t in range(tiers):
        f = t / (tiers - 1)
        hy = lerp(0.42, 1.03, f ** 0.9)
        rad = h * lerp(0.27, 0.10, f) * g.uniform(0.92, 1.1)
        drop = h * lerp(0.25, 0.19, f)
        c = lerp(np.array((x, y, z)), top, hy)
        turn = g.uniform(0, math.tau)
        m = arms if t < tiers - 2 else 5 if t < tiers - 1 else 4
        for k in range(m):
            a = turn + math.tau * k / m
            hw = math.pi / m * 1.32
            rr = rad * g.uniform(0.9, 1.12)
            dd = drop * g.uniform(0.9, 1.12)
            tipl = c + (rr * math.cos(a - hw) * 1.12, -dd, rr * math.sin(a - hw) * 1.12)
            tipr = c + (rr * math.cos(a + hw) * 1.12, -dd, rr * math.sin(a + hw) * 1.12)
            out = np.array((math.cos(a), 0.9, math.sin(a)))
            shade = lerp(0.72, 1.0, f) * g.uniform(0.9, 1.05)
            inner = (0.45 * shade, 0.5 * shade, 0.5 * shade, 1)
            tip = (min(1, shade), min(1, shade), min(1, shade * 0.97), 1)
            tri("static_trees", "leaves_a", [c, tipr, tipl], [(0.5, 0.97), (1.12, 0.02), (-0.12, 0.02)], [tuple(out / np.linalg.norm(out))] * 3, [inner, tip, tip], "leaf")
    SOLID.append((x, z, max(40, r0 * 1.5), 320))


PINES = [(7020, 9700, 820), (6900, 9400, 620), (7060, 11750, 900), (7300, 12200, 680), (8250, 12560, 860), (8640, 12640, 600), (9080, 12640, 760), (11200, 12660, 880), (11640, 12600, 640), (12350, 12420, 820),
         (12940, 11900, 700), (13020, 9520, 760), (11330, 7080, 820), (12980, 8000, 640)]
for k, (x, z, h) in enumerate(PINES):
    if EDGE.distance(Point(x, z)) < 60 or not VALLEY.contains(Point(x, z)):
        q = EDGE.interpolate(EDGE.project(Point(x, z)))
        d = np.array((10000 - q.x, 10000 - q.y))
        d = d / np.linalg.norm(d)
        x, z = q.x + d[0] * 95, q.y + d[1] * 95
    pine(x, z, h * 1.05, 900 + k)

CARD = "pine_a" if os.path.exists(f"{TEXTURES}/pine_a.png") else "leaves_a"


def cross(part, mat, x, y, z, w, h, turn, tint, cards=2, mode="leaf"):
    for k in range(cards):
        a = turn + math.pi * k / cards
        dx, dz = math.cos(a) * w / 2, math.sin(a) * w / 2
        p = [(x - dx, y, z - dz), (x + dx, y, z + dz), (x + dx, y + h, z + dz), (x - dx, y + h, z - dz)]
        low = tuple(0.72 * c for c in tint[:3]) + (1.0,)
        quad(part, mat, p, [(0.01, 0.01), (0.99, 0.01), (0.99, 0.99), (0.01, 0.99)], [(0, 1, 0)] * 4, [low, low, tint, tint], mode)


for i in range(N):  # small pines on the ledges and on the crest
    g = np.random.default_rng(3000 + i)
    for r, chance in ((2, 0.2), (5, 0.42)):
        if g.random() < chance * (1 + 1.6 * fbm(CL[i, 2][0], CL[i, 2][2], 700)) and i not in (FALLCOL, FALLCOL - 1):
            s = g.uniform(0.3, 0.7)
            a = lerp(lerp(CL[i, r], CL[i + 1, r], s), lerp(CL[i, r + 1], CL[i + 1, r + 1], s), 0.55 if r == 2 else 0.25)
            wide = np.linalg.norm(CL[i, r + 1] - CL[i, r])
            if wide < 90:
                continue
            h = g.uniform(260, 420) if r == 2 else g.uniform(380, 640)
            cross("static_trees", CARD, a[0], a[1] - 25, a[2], h * 0.55, h, g.uniform(0, 3), (0.9, 0.95, 0.95, 1.0))


# ------------------------------------------------------------------ stumps and small plants
def stump(x, z, r, h, seed):
    g = np.random.default_rng(seed)
    y = ground_at(x, z)
    m = 7
    a0 = g.uniform(0, 6)
    bot = [np.array((x + r * 1.25 * math.cos(a0 + math.tau * k / m), y - 8, z + r * 1.25 * math.sin(a0 + math.tau * k / m))) for k in range(m)]
    topv = [np.array((x + r * math.cos(a0 + math.tau * k / m), y + h * g.uniform(0.92, 1.08), z + r * math.sin(a0 + math.tau * k / m))) for k in range(m)]
    for k in range(m):
        j = (k + 1) % m
        nr = [((q[0] - x) / r, 0.25, (q[2] - z) / r) for q in (bot[j], bot[k], topv[k], topv[j])]
        quad("static_rocks", "wood_log", [bot[j], bot[k], topv[k], topv[j]], [(j / m if j else 1, 0), (k / m, 0), (k / m, .5), (j / m if j else 1, .5)], nr, [(.6, .58, .5, 1)] * 2 + [(.95, .9, .85, 1)] * 2)
    for k in range(1, m - 1):
        ix = (0, k + 1, k)
        tri("static_rocks", "wood_end", [topv[i] for i in ix], [(0.5 + 0.47 * (topv[i][0] - x) / r, 0.5 - 0.47 * (topv[i][2] - z) / r) for i in ix], [(0, 1, 0)] * 3)
    SOLID.append((x, z, r * 1.1, h))


for k, (x, z, r, h) in enumerate([(9030, 11560, 58, 62), (11060, 9560, 50, 48), (8540, 9450, 44, 40), (10560, 12080, 52, 70)]):
    stump(x, z, r, h, 50 + k)

BLOCK = [Point(x, z).buffer(r + 30) for x, z, r, _ in SOLID]
NOPLANT = unary_union([PATH.buffer(10), PEN["hex"].buffer(-20), PEN["pond"].buffer(-25), PEN["aviary"], PEN["long"].buffer(-30), BROOK.buffer(70), Point(9560, 10300).buffer(230), PLAZA.buffer(330)] + BLOCK)
KEEP = prep(VALLEY.buffer(-45).difference(NOPLANT))
plants = 0
spots = []
for src, step, off in ((PATH, 300, 55), (PEN["round"], 420, 35), (PEN["hex"], 380, 45), (PEN["pond"], 330, 40), (PEN["terraces"], 420, 45), (PEN["long"], 420, 40), (PEN["aviary"], 420, 40), (VALLEY, 480, -110)):
    for r in rings(src.buffer(off)):
        m = round(r.length / step)
        for k in range(m):
            q = r.interpolate((k + RNG.random()) / max(m, 1), normalized=True)
            spots.append((q.x + RNG.uniform(-30, 30), q.y + RNG.uniform(-30, 30)))
for _ in range(0):
    spots.append((RNG.uniform(7000, 13000), RNG.uniform(7200, 12700)))
used = []
for x, z in spots:
    if not KEEP.contains(Point(x, z)) or any(math.dist(u, (x, z)) < 150 for u in used):
        continue
    w = weights(x, z)
    if w["snow"] > 0.3 or w["rock"] > 0.55 or w["path"] > 0.3:
        continue
    used.append((x, z))
    y = ground_at(x, z) - 5
    u = RNG.random()
    warm = tuple(np.clip(np.array((1, 1, 0.9)) * RNG.uniform(0.82, 1.0), 0, 1)) + (1.0,)
    green = (0.78 * warm[0], 0.9 * warm[1], 0.85 * warm[2], 1.0)
    if u < 0.30:
        cross("static_plants", "flowers_a", x, y, z, 84, RNG.uniform(50, 66), RNG.uniform(0, 3), (1, 1, 1, 1.0), 1 if u < 0.19 else 2)
    elif u < 0.38 and PATH.distance(Point(x, z)) > 130 and os.path.exists(f"{TEXTURES}/bush_a.png"):
        s = RNG.uniform(95, 165)
        cross("static_plants", "bush_a", x, y - 0.24 * s, z, s * 1.2, s, RNG.uniform(0, 3), warm)
    else:
        cross("static_plants", "grass_tuft_a", x, y, z, RNG.uniform(64, 104), RNG.uniform(38, 64), RNG.uniform(0, 3), green, 2 if u < 0.55 else 1)

# ------------------------------------------------------------------ water
LEVEL = -25
for f in GROUND:
    p = [(G[i][0], LEVEL, G[i][2]) for i in f]
    if min(H[i] for i in f) > LEVEL - 1 or Point(np.mean(p, axis=0)[0::2]).distance(PEN["pond"]) > 60:
        continue
    t = []
    for i in f:
        d = clamp((LEVEL - H[i]) / 35)
        t.append((lerp(0.95, 0.50, d), lerp(0.98, 0.72, d), lerp(0.98, 0.78, d), lerp(0.55, 1.0, d)))
    tri("water_c_pond", "water_t", p, [(q[0] / 420, -q[2] / 420) for q in p], [(0, 1, 0)] * 3, t, "water")
m = 8
side = []
for k in range(m + 1):
    s = (BROOK.length - 120) * k / m
    a, b = BROOK.interpolate(max(0, s - 20)), BROOK.interpolate(s + 20)
    c = BROOK.interpolate(s)
    d = np.array((b.x - a.x, b.y - a.y))
    d /= np.linalg.norm(d)
    wd = 78 + 10 * math.sin(k * 2.1)
    y = brook_level(s) - (1.5 if k == m else 0)
    side.append(((c.x + d[1] * wd, y, c.y - d[0] * wd), (c.x - d[1] * wd, y, c.y + d[0] * wd), s))
if VALLEY:  # start at the cliff's foot, on its own edge
    ya = side[0][0][1]
for k in range(m):
    (a, b, s0), (c, d, s1) = side[k], side[k + 1]
    p = [a, b, d, c]
    if face_normal(p[:3])[1] < 0:
        p = [b, a, c, d]
    fade = [(0.86, 0.95, 1, 0.9)] * 2 + [(0.86, 0.95, 1, 0.9 if k < m - 1 else 0.5)] * 2
    quad("water_b_brook", "water_t", p, [(0, -s0 / 260), (0.55, -s0 / 260), (0.55, -s1 / 260), (0, -s1 / 260)], [(0, 1, 0)] * 4, fade, "water")

# ------------------------------------------------------------------ sky: dome, far white range, near ridge
C = np.array((10000.0, 0.0, 10000.0))
SEG, RAD = 12, 24000
el = [-3, 9, 24, 48]
vs = [0.03, 0.36, 0.72, 0.93]


def on_sky(az, e, r):
    a, e = math.radians(az), math.radians(e)
    return tuple(C + r * np.array((math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a))))


for k in range(SEG):
    a0, a1 = 360 * k / SEG, 360 * (k + 1) / SEG
    u0, u1 = k / 4, (k + 1) / 4
    for r in range(3):
        p = [on_sky(a0, el[r], RAD), on_sky(a1, el[r], RAD), on_sky(a1, el[r + 1], RAD), on_sky(a0, el[r + 1], RAD)]
        quad("sky_a_dome", "sky", p, [(u0, vs[r]), (u1, vs[r]), (u1, vs[r + 1]), (u0, vs[r + 1])], mode="sky")
    tri("sky_a_dome", "sky", [on_sky(a0, el[3], RAD), on_sky(a1, el[3], RAD), on_sky(0, 90, RAD)], [(u0, vs[3]), (u1, vs[3]), ((u0 + u1) / 2, 0.99)], [(0, 1, 0)] * 3, mode="sky")
for k in range(12):  # pale range on the horizon
    a0, a1 = 30 * k, 30 * (k + 1)
    p = [on_sky(a0, -1.5, 21000), on_sky(a1, -1.5, 21000), on_sky(a1, 10.5, 21000), on_sky(a0, 10.5, 21000)]
    quad("sky_b_far", "mountains_a", p, [(0, 0.02), (1, 0.02), (1, 0.98), (0, 0.98)], tint=[(0.93, 0.96, 1, 1)] * 4, mode="sky")
M = 30
g = np.random.default_rng(24)
crest = []
for k in range(M):  # summits, shoulders and passes
    az = 360 * k / M + g.uniform(-3.5, 3.5)
    north = 0.5 + 0.5 * math.cos(math.radians(az - 262))
    e = (8 + 9 * north) * (1.15, 0.84, 0.48, 0.66, 0.95, 0.45)[k % 6] * g.uniform(0.82, 1.2)
    crest.append((az, e, g.uniform(0.42, 0.62), g.uniform(-4, 4)))
crest.append((crest[0][0] + 360, *crest[0][1:]))


def far_light(k):
    a = math.radians(crest[k % M][0])
    slope = crest[(k + 1) % M][1] - crest[k % M - 1][1]
    facing = 0.5 - 0.5 * (math.cos(a) * -0.72 + math.sin(a) * 0.69)
    return clamp(0.62 + 0.2 * facing + 0.030 * slope * (1 if math.cos(a + math.pi / 2) * -0.72 + math.sin(a + math.pi / 2) * 0.69 < 0 else -1))


for k in range(M):
    (a0, e0, m0, j0), (a1, e1, m1, j1) = crest[k], crest[k + 1]
    lo = [on_sky(a0, -1, 17000), on_sky(a1, -1, 17000)]
    mi = [on_sky(a0 + j0, e0 * m0, 17600), on_sky(a1 + j1, e1 * m1, 17600)]
    hi = [on_sky(a0, e0, 18600), on_sky(a1, e1, 18600)]
    u0, u1 = k * 0.75, (k + 1) * 0.75
    c0, c1 = far_light(k), far_light(k + 1)
    rocky, white = np.array((0.86, 0.98, 1.0)), np.array((0.90, 0.95, 1.0))
    low = [tuple(np.clip(rocky * min(1, c * 1.25), 0, 1)) + (1.0,) for c in (c0, c1)]
    hig = [tuple(np.clip(white * min(1, c * 1.15), 0, 1)) + (1.0,) for c in (c0, c1)]
    quad("sky_c_range", "cliff", [lo[0], lo[1], mi[1], mi[0]], [(u0, 0.0), (u1, 0.0), (u1, 0.7), (u0, 0.7)], tint=[low[0], low[1], low[1], low[0]], mode="sky")
    quad("sky_c_range", "cliff_snow", [mi[0], mi[1], hi[1], hi[0]], [(u0, 0.05), (u1, 0.05), (u1, 0.97), (u0, 0.97)], tint=[hig[0], hig[1], hig[1], hig[0]], mode="sky")

# ------------------------------------------------------------------ faces nobody can see go away
ALLV, ALLF = [], []
for part in PARTS.values():
    if part.name.startswith("static_") and part.name != "static_plants":
        for t in part.tris:
            if not t[0].endswith("_a"):
                ALLF.append((len(ALLV), len(ALLV) + 1, len(ALLV) + 2))
                ALLV += [Vector(q) for q in t[1]]
ALL = BVHTree.FromPolygons(ALLV, ALLF)
EYES = []
g = np.random.default_rng(11)
for x in range(6900, 13400, 420):
    for z in range(6900, 13500, 420):
        x1, z1 = x + g.uniform(-150, 150), z + g.uniform(-150, 150)
        if VALLEY.buffer(-60).contains(Point(x1, z1)) and z1 < 13250:
            EYES.append(Vector((x1, ground_at(x1, z1) + (110 if len(EYES) % 3 == 0 else 420), z1)))


def seen(t):
    a, b, c = (Vector(q) for q in t[1])
    nn = (b - a).cross(c - a)
    two = t[0].endswith("_a")
    spots_ = [(a * i + b * j + c * (1 - i - j)) for i, j in ((.34, .33), (.9, .05), (.05, .9), (.05, .05), (.48, .48), (.48, .04), (.04, .48))]
    for s_ in spots_:
        for e_ in EYES:
            d = s_ - e_
            if not two and d.dot(nn) >= 0:
                continue
            hit = ALL.ray_cast(e_, d.normalized(), d.length - 4)
            if hit[0] is None:
                return True
    return False


lost = 0
memo = {}
for part in PARTS.values():
    if part.name.startswith(("static_", "water_a")) and part.name != "static_plants":
        keep = []
        for t in part.tris:
            key = tuple(t[1])
            if key not in memo:
                memo[key] = seen(t)
            if memo[key]:
                keep.append(t)
        lost += len(part.tris) - len(keep)
        part.tris = keep
print("hidden faces removed", lost)

# ------------------------------------------------------------------ bake
SUN = Vector((-0.50, 0.78, 0.48)).normalized()
SUNC, SKYC, BOUNCE = np.array((0.52, 0.44, 0.29)), np.array((0.64, 0.69, 0.79)), np.array((0.24, 0.22, 0.17))


def bvh(mats):
    v, f = [], []
    for part in PARTS.values():
        if not part.name.startswith("static_") or part.name == "static_plants":
            continue
        for t in part.tris:
            if (t[0] in ("leaves_a", CARD)) == mats:
                f.append((len(v), len(v) + 1, len(v) + 2))
                v += [Vector(q) for q in t[1]]
    return BVHTree.FromPolygons(v, f)


SOLIDS, LEAVES = bvh(False), bvh(True)
g = np.random.default_rng(5)
RAYS = []
for k in range(56):  # cosine weighted hemisphere, in a fixed order
    u, v = (k + 0.5) / 56, (k * 0.6180339) % 1
    RAYS.append((math.sqrt(u) * math.cos(math.tau * v), math.sqrt(1 - u), math.sqrt(u) * math.sin(math.tau * v)))
SUNS = [(SUN + Vector(g.normal(size=3) * 0.045)).normalized() for _ in range(9)]
cache = {}


def light(p, nrm, leaf):
    key = (round(p[0]), round(p[1]), round(p[2]), *(round(c, 1) for c in nrm), leaf)
    if key in cache:
        return cache[key]
    nn = Vector(nrm).normalized()
    tx = nn.orthogonal().normalized()
    tz = nn.cross(tx)
    o = Vector(p) + nn * 7 + Vector((0, 3, 0))
    sky = 0.0
    for a, b, c in RAYS:
        d = tx * a + nn * b + tz * c
        up = clamp(0.35 + 0.65 * d.y * 1.4) if d.y > 0 else 0.0
        if d.y <= 0 or SOLIDS.ray_cast(o, d, 1500)[0] is not None:
            continue
        if not leaf and LEAVES.ray_cast(o, d, 700)[0] is not None:
            up *= 0.45
        sky += up / 0.86
    sky /= len(RAYS)
    lit = 0.0
    if (nl := nn.dot(SUN)) > 0 or leaf:
        for d in SUNS:
            if SOLIDS.ray_cast(o, d, 9000)[0] is None:
                lit += 1.0 if leaf or LEAVES.ray_cast(o + d * 20, d, 2500)[0] is None else 0.35
        lit *= (max(nl, 0.25) if leaf else nl) / len(SUNS)
    sky = lerp(0.26, 1.0, min(1, sky))
    out = SKYC * sky + BOUNCE * (1 - 0.5 * nn.y) * (0.4 + 0.6 * sky) + SUNC * min(1, lit * 1.25)
    cache[key] = out
    return out


def ground_light(q, n_):
    """Ground corners under a stump, a trunk or a boulder take the light of the ground round it."""
    for x, z, r, h in SOLID:
        if math.dist((x, z), (q[0], q[2])) < r + 18:
            ring_ = [(x + (r + 75) * math.cos(a), z + (r + 75) * math.sin(a)) for a in (0.3, 1.35, 2.4, 3.44, 4.5, 5.5)]
            return 0.92 * np.mean([light((a, ground_at(a, b), b), n_, False) for a, b in ring_ if VALLEY.contains(Point(a, b))], axis=0)
    return light(q, n_, False)


def shade(t, ground=False):
    mat, p, uv, nrm, tint, mode = t
    out = []
    for q, n_, c in zip(p, nrm, tint):
        rgb = np.array(c[:3])
        if mode in ("bake", "leaf"):
            rgb = rgb * (ground_light(q, n_) if ground else light(q, n_, mode == "leaf")) * (1.12 if mode == "leaf" else 1.0)
        elif mode == "water":
            rgb = rgb * np.clip(light(q, (0, 1, 0), False) * 1.05, 0.45, 1)
        out.append(tuple(np.clip(rgb, 0, 1)) + (c[3],))
    return out


# ------------------------------------------------------------------ export
bpy.ops.wm.read_factory_settings(use_empty=True)
MATS = {}


def material(name):
    if name not in MATS:
        m_ = bpy.data.materials.new("tex_" + name)
        m_.use_nodes = True
        nt = m_.node_tree
        b = nt.nodes["Principled BSDF"]
        b.inputs["Roughness"].default_value = 1
        path = f"{TEXTURES}/{name}.png"
        if os.path.exists(path):
            im = nt.nodes.new("ShaderNodeTexImage")
            im.image = bpy.data.images.load(path, check_existing=True)
            nt.links.new(im.outputs[0], b.inputs["Base Color"])
            if name.endswith(("_a", "_t")):
                nt.links.new(im.outputs[1], b.inputs["Alpha"])
        m_.use_backface_culling = name not in ("leaves_a", "pine_a", "bush_a", "grass_tuft_a", "flowers_a")
        MATS[name] = m_
    return MATS[name]


def emit(name, tris, colours=None):
    """tris: part triangles; equal corners are shared."""
    me = bpy.data.meshes.new(name)
    index, verts, fs, mi, uvs, cols, mats = {}, [], [], [], [], [], []
    order = sorted({t[0] for t in tris}, key=lambda q: (LAYERS.index(q) if q in LAYERS else 99, q))
    for t, c in zip(tris, colours or [None] * len(tris)):
        f = []
        for q in t[1]:
            key = tuple(round(v, 2) for v in q) + ((t[0],) if name.startswith("water_") else ())
            if key not in index:
                index[key] = len(verts)
                verts.append((q[0], -q[2], q[1]))
            f.append(index[key])
        if len(set(f)) < 3:
            continue
        fs.append(f)
        mi.append(order.index(t[0]))
        uvs += t[2] if colours else []
        cols += c or [(1, 1, 1, 1)] * 3
    me.from_pydata(verts, [], fs)
    assert len(me.polygons) == len(fs)
    if colours:
        for o_ in order:
            me.materials.append(material(o_))
        me.polygons.foreach_set("material_index", mi)
        lay = me.uv_layers.new(name="UVMap")
        lay.data.foreach_set("uv", np.array(uvs, dtype=np.float32).ravel())
        at_ = me.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
        at_.data.foreach_set("color", np.array(cols, dtype=np.float32).ravel())
        me.color_attributes.active_color = at_
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return len(fs)


counts = {}
GNS = set(GN)
for name in sorted(PARTS):
    ts = PARTS[name].tris
    counts[name] = emit(name, ts, [shade(t, name == "static_ground" or (name == "water_a_fade" and t[3][0] in GNS)) for t in ts])

# ------------------------------------------------------------------ collision
counts["col_floor_valley"] = emit("col_floor_valley", [("", [tuple(G[i]) for i in f]) for f in GROUND])


def wall(name, loop, lo, hi, inward):
    """Vertical quads along a closed (x, z) loop, seen from the inside or from the outside."""
    ts = []
    poly = Polygon(loop)
    for a, b in zip(loop, loop[1:] + loop[:1]):
        mid = np.array(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        p = [(a[0], lo, a[1]), (b[0], lo, b[1]), (b[0], hi, b[1]), (a[0], hi, a[1])]
        fn = face_normal(p[:3])
        if poly.contains(Point(mid[0] + fn[0] * 3, mid[1] + fn[2] * 3)) != inward:
            p.reverse()
        ts += [("", [p[0], p[1], p[2]]), ("", [p[0], p[2], p[3]])]
    counts[name] = counts.get(name, 0) + emit(name, ts)


inner = VALLEY.buffer(-62).intersection(Polygon([(5000, 5000), (15000, 5000), (15000, 13250), (5000, 13250)]))
inner = max(getattr(inner, "geoms", [inner]), key=lambda q: q.area).simplify(22)
wall("col_wall_valley", list(inner.exterior.coords)[:-1], -150, 1500, True)
k = 0
for x, z, r, h in SOLID:
    if inner.exterior.distance(Point(x, z)) < 5 and not inner.contains(Point(x, z)):
        continue
    sides = 4 if r < 60 else 6
    g0 = ground_at(x, z)
    wall(f"col_wall_solid_{k:02d}", [(x + r * math.cos(math.tau * (j + .5) / sides), z + r * math.sin(math.tau * (j + .5) / sides)) for j in range(sides)], g0 - 60, g0 + max(90, h), False)
    k += 1
deep = PEN["pond"].buffer(-235).simplify(18)
deep = max(getattr(deep, "geoms", [deep]), key=lambda q: q.area)
wall("col_wall_pond_deep", list(deep.exterior.coords)[:-1], -120, 70, False)

bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", export_yup=True, export_normals=False, export_vertex_color="ACTIVE", export_all_vertex_colors=False,
                          export_image_format="NONE", export_animations=False, export_skins=False, export_morph=False)
vis = sum(v for k_, v in counts.items() if not k_.startswith("col_"))
for k_, v in counts.items():
    if not k_.startswith("col_wall_solid"):
        print(f"{k_:22s} {v}")
print("visible", vis, "| collision", sum(counts.values()) - vis, "| walls solids", k)
by = {}
for part in PARTS.values():
    for t in part.tris:
        by[t[0]] = by.get(t[0], 0) + 1
print("materials", by)
uvm = max(max(abs(q[0]), abs(1 - q[1])) for part in PARTS.values() for t in part.tris for q in t[2])
print("largest |uv|", round(uvm, 2))
