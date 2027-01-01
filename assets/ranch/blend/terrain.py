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
from shapely.geometry import LineString, Point, Polygon, box
from shapely.affinity import translate
from shapely.ops import unary_union
from shapely.prepared import prep

LAYOUT, PENS, TEXTURES, OUT = sys.argv[1:5]
L = json.load(open(LAYOUT))
PEN = {k: Polygon(v) for k, v in json.load(open(PENS)).items() if not k.startswith("_")}
RNG = np.random.default_rng(1207)
TILE = {"grass": 480, "path": 500, "mud": 460, "sand": 480, "straw": 320, "snow": 480, "rock": 420, "cliff": 820, "stonewall": 210}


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
def curve(pts, wob=70):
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
CORRIDOR = LineString([(10000, 12400), (10000, 12950), (10000, 14000)])
paths = []
for i, p in enumerate(L["paths"]):
    pts = [(p[k], p[k + 1]) for k in range(0, len(p), 2)]
    wide = 165 if i == 0 or i == 3 else 105
    paths.append(curve(pts).buffer(wide, quad_segs=3))
paths.append(CORRIDOR.buffer(165, quad_segs=3))
PATH = unary_union(paths + [PLAZA.buffer(430), Point(9560, 10480).buffer(230)])

# foot of the cliffs. The town camera only looks to -z from 620 south of the hunter: the sides run straight down to the south, so that
# nothing tall stands south of a place one walks on, and the south face is far behind the walkable edge
ring = []
for k in range(200):
    a = math.tau * k / 200
    c, s = math.cos(a), math.sin(a)
    rz, e_ = (3230, 2.9) if s < 0 else (3060, 6.0)
    r = (abs(c / 3430) ** e_ + abs(s / rz) ** e_) ** (-1 / e_)
    r += (230 * noise(c * 2.3 + 5, s * 2.3 + 8) + 120 * noise(c * 6 + 50, s * 6)) * (1 - 0.7 * smooth(s * 1.4))
    ring.append((10000 + r * c, 9960 + r * s))
GAP = LineString([(10000, 12000), (10000, 14150)])
VALLEY = unary_union([Polygon(ring)] + [PEN[k].buffer(190) for k in PEN] + [GAP.buffer(540, cap_style="flat")])
VALLEY = Polygon(VALLEY.buffer(140).buffer(-280).buffer(140).exterior)
ext = VALLEY.exterior
p0 = ext.interpolate(ext.project(Point(L["brook"]["points"][0])))
BROOK = LineString([(p0.x, p0.y)] + [q for q in L["brook"]["points"] if math.dist(q, (p0.x, p0.y)) > 130 and q[0] > p0.x] + [[7600, 8370]])
n = round(ext.length / 330)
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

# x, z, radius, half height, sink, snow
ROCKS = [
    (9500, 12900, 120, 70, .35, 0), (10520, 12880, 130, 82, .35, 1), (9440, 12420, 95, 66, .3, 0), (10640, 12480, 110, 74, .3, 1), (10530, 12330, 58, 40, .3, 0),
    (6800, 10460, 165, 130, .3, 1), (7170, 10020, 88, 60, .3, 0), (13190, 10080, 185, 150, .3, 1), (12830, 9780, 95, 62, .3, 0), (7150, 8330, 85, 56, .35, 0), (7210, 7850, 75, 52, .35, 1),
    (8560, 7120, 140, 118, .3, 1), (11620, 7230, 165, 130, .3, 1), (11050, 9330, 105, 68, .35, 0), (11420, 7900, 80, 56, .3, 0),
    (8930, 11900, 112, 70, .3, 1), (11050, 11900, 85, 52, .3, 0), (12650, 7560, 110, 84, .3, 1), (8030, 9085, 78, 52, .3, 0), (8575, 9040, 84, 58, .3, 1)]
STACKS = [(6500, 9000, 250, 400), (6500, 11150, 270, 480), (13450, 10950, 280, 470), (10350, 6750, 240, 300), (12500, 7000, 240, 420)]
STACKS = [(*EDGE.interpolate(EDGE.project(Point(x, z))).coords[0], r, h) for x, z, r, h in STACKS]  # leaning on the cliffs
PINES = [(6740, 9800, 820), (6690, 9420, 620), (6720, 11420, 900), (6760, 12080, 700), (9290, 12980, 800), (9080, 13250, 620), (10760, 13010, 880), (10980, 13300, 640),
         (13270, 11700, 760), (13300, 9480, 760), (11240, 6830, 820), (13200, 7900, 640), (8880, 6830, 680), (12250, 6960, 600)]

# where one walks: a soft rectangle, its south edge and the entrance lane, minus the 640 units north of whatever could hide the hunter.
# Seen from 315 up and 620 behind, something h high hides a head at 160 as long as it is nearer than 4 (h - 160).
WALKS = L["walkable"]
loop = []
for k in range(160):
    a = math.tau * k / 160
    c, s = math.cos(a), math.sin(a)
    r = (abs(c / WALKS["side_radius"]) ** 7 + abs(s / 4000) ** 7) ** (-1 / 7) + 70 * noise(c * 5 + 20, s * 5 + 3)
    loop.append((10000 + r * c, 9960 + r * s))
SOUTH = [(x, WALKS["south_edge_z"] + 55 * noise(x / 330, 12.5)) for x in range(5000, 15001, 120)]
LANE = WALKS["entrance_lane"]
LANE = Polygon([(10000 + a * LANE["half_width"], b) for a, b in ((-1, 11800), (1, 11800), (1, LANE["to_z"]), (-1, LANE["to_z"]))])
WALK = Polygon(loop).intersection(Polygon(SOUTH + [(15000, 5000), (5000, 5000)])).union(LANE).intersection(VALLEY.buffer(-62))


def swept(shape, reach):
    return unary_union([shape.buffer(6).union(t_) for t_ in [unary_union([translate(shape, 0, -d) for d in range(0, int(reach) + 1, 60)]).buffer(20)]])


CLIFF = Polygon([(4000, 4000), (16000, 4000), (16000, 16000), (4000, 16000)]).difference(VALLEY)
WALK = WALK.difference(unary_union([translate(CLIFF, 0, -d) for d in range(0, 661, 60)]))
for x, z, r, h, s_, _ in ROCKS:
    if not WALK.buffer(-150).contains(Point(x, z)) and (top := 2 * h * (1 - s_)) > 165:
        WALK = WALK.difference(swept(Point(x, z).buffer(r), min(640, 4 * (top - 160))))
for x, z, r, h in STACKS:
    WALK = WALK.difference(swept(Point(x, z).buffer(r), 640))
for x, z, h in PINES:
    WALK = WALK.difference(swept(Point(x, z).buffer(0.24 * h), 640))
WALK = WALK.buffer(-90).buffer(150).buffer(-60).union(LANE).buffer(0)
WALK = Polygon(max(getattr(WALK, "geoms", [WALK]), key=lambda q: q.area).exterior).simplify(18)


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
    clear = smooth((pen - 60) / 200) * smooth((onpath - 20) / 170)
    h += smooth((330 - edge) / 330) * (38 + 45 * fbm(x, z, 500)) * clear
    out = WALK.distance(p)  # the low bank that marks the edge; the camera passes over it
    h += (58 * smooth(out / 115) + 62 * smooth((out - 130) / 420)) * (1 + 0.35 * fbm(x, z, 240)) * clear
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
SNOW = [(6990, 9330, 240), (7060, 11800, 250), (7820, 12420, 230), (9000, 6900, 220), (11300, 7060, 240), (13030, 9650, 230), (12700, 12330, 250),
        (12450, 8750, 210), (12520, 7960, 170), (11870, 8900, 140), (12850, 7500, 300), (10780, 12380, 170), (9200, 12560, 150)]
LAYERS = ["grass", "path", "mud", "sand", "straw", "rock", "snow"]


def blob(x, z, r, k):
    a = [math.tau * i / 20 for i in range(20)]
    return Polygon([(x + math.cos(t) * r * (1 + 0.42 * noise(math.cos(t) * 1.5 + 9 * k, math.sin(t) * 1.5 + 4)),
                     z + 0.8 * math.sin(t) * r * (1 + 0.42 * noise(math.cos(t) * 1.5 + 9 * k, math.sin(t) * 1.5 + 4))) for t in a])


# Edges that are painted, not blended: shape, units inside and outside its outline taken by the strip, units per repeat along it.
# The strip's picture carries the ragged limit, so it holds whatever alpha the stage discards.
EDGES = {
    "path": (PATH.buffer(40).buffer(-40), 50, 75, 290),
    "sand": (unary_union([PEN["pond"].buffer(20), BROOK.buffer(85)]).buffer(60).buffer(-60).difference(PATH.buffer(-60)), 50, 80, 290),
    "snow": (unary_union([blob(x, z, r, k) for k, (x, z, r) in enumerate(SNOW)]).difference(unary_union([PATH.buffer(85), PEN["pond"].buffer(-20)])).buffer(-50).buffer(70), 60, 80, 300)}
LINES = {}


def rings(poly):
    for g in getattr(poly, "geoms", [poly]):
        if g.area > 0:
            yield g.exterior
            yield from g.interiors


for k, (poly, *_) in EDGES.items():
    LINES[k] = [(r, max(1, round(r.length / EDGES[k][3]))) for r in rings(poly)]
EDGES_IN = {k: prep(v[0]) for k, v in EDGES.items()}


def across(layer, x, z):
    """(how far into the strip, 0 outside to 1 inside; repeats along the outline)"""
    poly, inside, outside, _ = EDGES[layer]
    p = Point(x, z)
    line, count = min(LINES[layer], key=lambda q: q[0].distance(p))
    d = line.distance(p) * (-1 if EDGES_IN[layer].contains(p) else 1)
    v = clamp((outside - d) / (inside + outside))
    return 0.0 if v < 0.07 else 1.0 if v > 0.93 else v, line.project(p) / line.length * count, count




def weights(x, z):
    p = Point(x, z)
    nz = fbm(x, z, 170)
    w = dict.fromkeys(LAYERS, 0.0)
    w["grass"] = 1.0

    def inside(name, soft=80, off=0):
        d = PEN[name].exterior.distance(p) * (1 if PEN[name].contains(p) else -1)
        return clamp(0.5 + (d - off + 30 * nz) / soft)
    w["mud"] = inside("hex", 90, 10)
    for k in EDGES:
        w[k] = across(k, x, z)[0]
    w["straw"] = inside("aviary", 70, 5)
    e = envelope(z)
    if e > 0.05 and x > 11500:
        rock = 0.0
        for (a, wd) in (step1(z), step2(z)):
            if wd < 120:
                out = max(a - x, x - a - wd, 0)
                rock = max(rock, clamp(1.15 - out / 75))
        if x > 11700:
            rock = max(rock, clamp(0.45 + 1.5 * fbm(x + 40, z, 420)))
        w["rock"] = rock * smooth(e * 2.2)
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


def outline(ring_, step, gap):
    """Points along a closed line, tied together so that no triangle crosses it."""
    global hard
    m = max(5, round(ring_.length / step))
    mine = [add(*ring_.interpolate(k / m, normalized=True).coords[0], gap) for k in range(m)]
    hard += [(i, j) for i, j in zip(mine, mine[1:] + mine[:1]) if i is not None and j is not None]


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
for k, step in (("path", 300), ("sand", 300), ("snow", 250)):
    poly, inside, outside, _ = EDGES[k]
    for d in (outside, -inside):
        for r in rings(poly.buffer(d)):
            outline(r, step, 48)
for d, step in ((60, 380),):  # foot and top of the bank
    for r in rings(WALK.buffer(d)):
        along(r, step, 110)
for k in ("hex", "aviary"):
    for d in (-60, 45):
        for r in rings(PEN[k].buffer(d)):
            along(r, 340 if k == "hex" else 250, 110, 8)
for r in rings(PEN["long"].buffer(-150)):
    along(r, 250, 110, 12)
along(LineString([(9400, 7620), (10500, 7620)]), 250, 110, 12)
for _ in range(14000):
    x, z = RNG.uniform(6200, 13800), RNG.uniform(6400, 14300)
    add(x, z, 520)

LONGEST = 720  # the console drops a whole triangle when a corner beside the camera leaves its 4096-pixel window: no long edge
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
W = [{k: w if k == "grass" or k in EDGES else clamp((w - 0.16) / 0.68) for k, w in weights(*v).items()} for v in vv]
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


def sunlit(x, z):
    """Large soft areas of light and shade over the whole valley, as left by clouds and high crests: 0 to 1."""
    return smooth(0.52 + 1.25 * fbm(x + 240, z - 310, 1050) + 0.45 * fbm(x, z, 420))


def mood(x, z, depth=1.0):
    """Colour of that light: shade is darker and bluer, light is warm.  Near the cliffs the ground is always in shade."""
    k = sunlit(x, z) * lerp(0.35, 1.0, smooth(EDGE.distance(Point(x, z)) / 520))
    return lerp(np.ones(3), lerp(np.array((0.50, 0.57, 0.60)), np.array((1.0, 0.97, 0.98)), k), depth)


def tint_of(layer, x, z):
    b = fbm(x + 500, z + 900, 260)
    if layer == "grass":
        dry = clamp(0.35 + 1.6 * fbm(x + 900, z + 77, 520))
        c = lerp(np.array((0.86, 0.91, 0.88)), np.array((1.0, 0.94, 0.94)), dry) + b * 0.10
        c = c * mood(x, z)
        near = PATH.distance(Point(x, z))  # trodden, browner beside the paths
        c = c * lerp(np.array((1.06, 0.98, 0.88)), np.ones(3), smooth(near / 260))
    elif layer == "path":
        c = (np.array((1.0, 0.96, 0.92)) + b * 0.22) * mood(x, z, 0.75) * lerp(0.88, 1.03, smooth((EDGES["path"][0].exterior.distance(Point(x, z)) - 30) / 90))
    elif layer == "snow":
        c = np.array((0.84, 0.91, 1.0)) * mood(x, z, 0.45)
    else:
        c = (np.array((0.97, 0.96, 0.94)) + b * 0.14) * mood(x, z, 0.7)
    return tuple(np.clip(c, 0.2, 1))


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
        if l in EDGES:
            if max(w[l] for w in ws) == 0:
                continue
            tt = [tint_of(l, q[0], q[2]) + (1.0,) for q in p]
            if min(w[l] for w in ws) < 1:
                al = [across(l, q[0], q[2]) for q in p]
                us = [a[1] - al[0][1] for a in al]
                us = [u - round(u / a[2]) * a[2] for u, a in zip(us, al)]  # across the place where the outline closes
                if max(us) - min(us) > 1.7:  # a narrow corner: follow the ground instead
                    us = [(q[0] + q[2]) / EDGES[l][3] for q in p]
                u0 = al[0][1] % 1
                tri("water_a_fade", l + "_edge_t", p, [(u0 + u, lerp(0.03, 0.97, a[0])) for u, a in zip(us, al)], nrm, tt)
            else:
                tri("static_ground" if k == base else "water_a_fade", l, p, planar(l, p, steep), nrm, tt)
            continue
        al = [1.0 if k == base else w[l] for w in ws]
        if max(al) < 0.25:
            continue
        tt = [tint_of(l, q[0], q[2]) + (float(a),) for q, a in zip(p, al)]
        if steep and k == base and PEN["terraces"].buffer(70).contains(Point(*np.mean(p, axis=0)[0::2])):
            tri("static_ground", "stonewall", p, planar("stonewall", p, True), nrm, [(1, 0.98, 0.94, 1)] * 3)
            break
        tri("static_ground" if k == base else "water_a_fade", l, p, planar(l, p, steep), nrm, tt)

# ------------------------------------------------------------------ cliffs
N = len(FOOT)
HEIGHTS = [(0, 1350), (45, 1300), (80, 900), (100, 900), (135, 1300), (180, 1600), (215, 1150), (250, 640), (285, 560), (320, 900), (360, 1350)]


def cliff_height(x, z):
    a = math.degrees(math.atan2(z - 9960, x - 10000)) % 360
    for (a0, h0), (a1, h1) in zip(HEIGHTS, HEIGHTS[1:]):
        if a0 <= a <= a1:
            return lerp(h0, h1, smooth((a - a0) / (a1 - a0)))


rows, arc = [], 0.0
total = sum(math.dist(FOOT[i], FOOT[(i + 1) % N]) for i in range(N))
scale_u = round(total / TILE["cliff"]) / total
U, SNOWY = [], []  # snow: how far it hangs under the ledge and under the crest, 0 = none
ledge = 0.5
for i, (x, z) in enumerate(FOOT):
    a, b = FOOT[i - 1], FOOT[(i + 1) % N]
    t = np.array((b[0] - a[0], b[1] - a[1]))
    t /= np.linalg.norm(t)
    o = np.array((t[1], -t[0]))
    if VALLEY.contains(Point(x + o[0] * 30, z + o[1] * 30)):
        o = -o
    g = height(x, z)
    top = cliff_height(x, z) * (1 + 0.16 * RNG.uniform(-1, 1) + 0.34 * fbm(x, z, 900))
    if z > 12600:
        top = max(700, min(top, 1000))
    crag = RNG.uniform(80, 210) if i % 3 == 1 else RNG.uniform(-10, 60)  # buttresses and recesses, never into the valley
    ledge = clamp(0.3 * ledge + 0.7 * RNG.uniform(-0.8, 1.5)) * 1.35
    if i in (FALLCOL, (FALLCOL + 1) % N):
        crag, ledge = -10, 0.3
    q = top * clamp(0.44 + 0.34 * fbm(x, z, 800) + RNG.uniform(-0.05, 0.05))
    w_ = 24 + 150 * ledge
    low = 0.0 if ledge < 0.25 or fbm(x, z, 380) + 0.12 * (z < 9500) < -0.05 else min(0.4 * q, RNG.uniform(70, 150))
    high = min(0.34 * (top - q), RNG.uniform(90, 240))
    SNOWY.append((low, high))
    lip = g + q + 18 + 0.35 * w_
    prof = [(0, g), (22 + crag * 0.45, g + 0.48 * q), (44 + crag * 0.9, g + q - max(low, 30)), (52 + crag, g + q), (62 + crag + w_, lip), (96 + 0.8 * crag + w_, lerp(lip, top, 0.45)),
            (130 + 0.6 * crag + w_, max(lip + 20, top - high)), (176 + 0.5 * crag + w_ + RNG.uniform(-30, 30), top), (560 + 150 * ledge, top + RNG.uniform(50, 180))]
    rows.append([(x + o[0] * d, y, z + o[1] * d) for d, y in prof])
    U.append(arc * scale_u)
    arc += math.dist((x, z), b)
U.append(arc * scale_u)
rows.append(rows[0])
SNOWY.append(SNOWY[0])
CL = np.array(rows)
LAST = CL.shape[1] - 2  # the slope behind the crest
# The rock does not repeat in one line: every few columns, between two creases, the picture starts elsewhere, is mirrored, larger or smaller;
# and the lower and the upper band each have their own run.  "rock" is the second arrangement, in big blocks.
LOOK = []
for band in range(2):
    look, left = [], 0
    for i in range(N):
        if left <= 0 or i == FALLCOL:
            left = int(RNG.integers(2, 5))
            now = (float(RNG.random()), float(RNG.random()), float(RNG.uniform(0.82, 1.3)), 1 if RNG.random() < 0.5 else -1,
                   "rock" if RNG.random() < 0.34 and (not look or look[-1][4] == "cliff") else "cliff", float(RNG.uniform(0.84, 1.05)), float(RNG.uniform(-1, 1)))
        look.append(now)
        left -= 1
    LOOK.append(look)


def rock_uv(i, k, band):
    du, dv, size, way, mat, *_ = LOOK[band][i]
    t_ = size * (TILE["cliff"] if mat == "cliff" else 520)
    return (du + way * (U[k[0]] / scale_u) / t_, dv + CL[k][1] / t_)


CNRM = np.zeros_like(CL)
CF = [(i, r, [(i, r), (i + 1, r), (i + 1, r + 1), (i, r + 1)]) for i in range(N) for r in range(CL.shape[1] - 1)]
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
WHITE = np.array((0.88, 0.94, 1.0))
for i, r, c in CF:
    if r == LAST and CL[i, r][1] > CL[i, r + 1][1] + 30:
        continue
    c = c[::-1] if flip else c
    p = [tuple(CL[k]) for k in c]
    band = 0 if r < 3 else 1
    mat = LOOK[band][i][4]
    uv = [rock_uv(i, k, band) for k in c]
    white = lambda k: False
    lows = SNOWY[i][0] > 0, SNOWY[i + 1][0] > 0
    wide = [np.linalg.norm(CL[q, 4] - CL[q, 3]) for q in (i, i + 1)]
    if r == 2 and any(lows):  # the snow of the ledge hangs over its lip; the painted limit fades out toward a bare column
        mat = "cliff_snow"
        uv = [(U[k[0]] * 1.1, 0.04 if k[1] == 2 else 0.97 if SNOWY[k[0]][0] else 0.12) for k in c]
        white = lambda k: k[1] == 3 and SNOWY[k[0]][0] > 0
    elif r == 3:
        if all(lows):
            mat, uv = "snow", [(q[0] / 420, -q[2] / 420) for q in p]
            white = lambda k: True
        elif any(lows):
            mat = "cliff_snow"
            uv = [(U[k[0]] * 1.1, (0.97 if k[1] == 3 else 0.8) if SNOWY[k[0]][0] else 0.12) for k in c]
            white = lambda k: SNOWY[k[0]][0] > 0
        elif min(wide) > 75:
            mat, uv = "grass", [(q[0] / 560, -q[2] / 560) for q in p]
        else:
            uv = [(rock_uv(i, k, band)[0], rock_uv(i, k, band)[1] + (0.12 if k[1] == 4 else 0)) for k in c]
    elif r == LAST - 1:
        mat, uv = "cliff_snow", [(U[k[0]], 0.03 if k[1] == r else 0.97) for k in c]
        white = lambda k: k[1] == LAST
    elif r == LAST:
        mat, uv = "snow", [(q[0] / 600, -q[2] / 600) for q in p]
        white = lambda k: True
    look = LOOK[band][i]
    t = []
    for k in c:
        q = CL[k]
        v = 0.84 + 0.58 * fbm(q[0] + 0.3 * q[1], q[2] - 0.3 * q[1], 520) + 0.08 * math.sin(q[1] / 120 + 2.5 * fbm(q[0], q[2], 900))
        v *= lerp(0.72, 1.06, smooth((q[1] - CL[k[0], 0][1]) / 420))  # a dark foot, a pale head
        w_ = clamp(0.5 + 1.5 * fbm(q[0] - 700, q[2] + q[1], 900) + 0.2 * look[6])
        col = np.array((lerp(0.88, 1.0, w_), 0.98, lerp(1.0, 0.90, w_))) * v * look[5]
        if k[1] == 0:
            col = col * np.array((0.66, 0.78, 0.60))  # damp, mossy foot
        elif k[1] in (1, 5) and fbm(q[0] * 3, q[2] * 3, 500) > 0.22:
            col = col * np.array((0.62, 0.68, 0.70))  # a wet streak
        elif k[1] in (3, 4) and mat == "grass":
            col = np.array((0.72, 0.80, 0.62))
        if white(k):
            col = WHITE
        t.append(tuple(np.clip(col, 0, 1)) + (1.0,))
    nr = [tuple(0.55 * CNRM[k] + 0.45 * face_normal(p[:3])) for k in c]
    quad("static_cliffs", mat, p, uv, nr, t)
    if i == FALLCOL and r < 4:  # the brook falls along this column, on the very same triangles
        ys = [CL[k][1] / 260 for k in c]
        quad("water_b_brook", "water_t", p, [(0.0 if k[0] == i else 0.55, y) for k, y in zip(c, ys)], [(0, 1, 0)] * 4, [(0.92, 0.97, 1, 0.95 if k[1] else 1.0) for k in c], "water")


# ------------------------------------------------------------------ rocks
def boulder(x, z, r, hgt, seed, sink=0.25, snow=False, part="static_rocks", squash=1.0, count=15, rock="rock"):
    """A worn block: a ball cut by a few soft planes, shaded round."""
    import bmesh
    g = np.random.default_rng(seed)
    b = bmesh.new()
    around, up_ = (8, 4) if r > 140 else (7, 3) if r > 72 else (5, 2)
    spin = g.uniform(0, 1)
    rows_ = [[b.verts.new((math.sin(t_) * math.cos(a_), math.cos(t_), math.sin(t_) * math.sin(a_))) for a_ in (math.tau * (k + 0.5 * (j % 2) + spin) / around for k in range(around))]
             for j, t_ in enumerate(math.pi * 0.80 * (j + 1) / up_ for j in range(up_))]
    tip = b.verts.new((0, 1, 0))
    for k in range(around):
        n1 = (k + 1) % around
        b.faces.new((tip, rows_[0][n1], rows_[0][k]))
        for j in range(up_ - 1):
            k0, k1 = (k, n1) if j % 2 == 0 else (k, n1)
            u_, d_ = rows_[j], rows_[j + 1]
            if j % 2 == 0:  # the next row is turned half a step
                b.faces.new((u_[k0], u_[k1], d_[k0]))
                b.faces.new((u_[k1], d_[k1], d_[k0]))
            else:
                b.faces.new((u_[k0], u_[k1], d_[k1]))
                b.faces.new((u_[k0], d_[k1], d_[k0]))
    cuts = [(unit_ / np.linalg.norm(unit_), g.uniform(0.50, 0.80)) for unit_ in g.normal(size=(9, 3)) * (1, 0.55, 1)]
    base = ground_at(x, z) + hgt * (1 - 2 * sink)
    for v in b.verts:
        q = np.array(v.co)
        q = q * (1 + 0.20 * noise(q[0] * 1.3 + seed, q[2] * 1.3 + q[1]))
        for d_, at_ in cuts:
            over = q @ d_ - at_
            if over > 0:
                q = q - d_ * over * 0.96
        v.co = q * np.array((r, hgt, r * squash)) * 1.22 + (x, base, z)
    b.normal_update()
    tris = []
    for f in b.faces:
        p, n_ = [np.array(v.co) for v in f.verts], [np.array(v.normal) for v in f.verts]
        if face_normal(p) @ (np.mean(p, axis=0) - (x, base, z)) < 0:
            p, n_ = p[::-1], n_[::-1]
        n_ = [m_ if m_ @ (q - (x, base, z)) > 0 else -m_ for m_, q in zip(n_, p)]
        tris.append((p, n_))
    b.free()
    tris = [(p, n_) for p, n_ in tris if max(q[1] - ground_at(q[0], q[2]) for q in p) > 2 and face_normal(p)[1] > -0.7]
    crown = max(1, max(q[1] for p, _ in tris for q in p) - base)
    t = 300 if r > 140 else 210
    for p, n_ in tris:
        fn = face_normal(p)
        lay = [clamp((q[1] - base) / crown * 1.15 + 0.10 * math.sin(3 * math.atan2(q[2] - z, q[0] - x) + seed)) for q in p]  # the snow's painted limit goes round the crown
        top = snow and max(lay) > 0.42 and np.mean(lay) > 0.34
        a = [math.atan2(q[2] - z, q[0] - x) for q in p]
        flat_ = [math.hypot(q[0] - x, q[2] - z) for q in p]
        if min(flat_) < 0.2 * r:  # the crown's middle has no side of its own
            k_ = int(np.argmin(flat_))
            o1, o2 = (a[j] for j in range(3) if j != k_)
            a[k_] = o1 + math.remainder(o2 - o1, math.tau) / 2
        a = [q - math.tau if q - a[0] > math.pi else q + math.tau if a[0] - q > math.pi else q for q in a]
        if fn[1] > 0.8 and not top:
            uv = [(q[0] / t, -q[2] / t) for q in p]
        else:
            uv = [(q * r / t + seed * 0.37, q_[1] / t) for q, q_ in zip(a, p)]
        if top:
            uv = [(u_[0], lerp(0.05, 0.97, clamp((l_ - 0.3) / 0.45))) for u_, l_ in zip(uv, lay)]
        for j in (0, 1):  # never more than 1.7 repeats on one face
            c_, far = sum(q[j] for q in uv) / 3, max(q[j] for q in uv) - min(q[j] for q in uv)
            if far > 1.7:
                uv = [tuple(c_ + (v_ - c_) * 1.7 / far if i == j else v_ for i, v_ in enumerate(q)) for q in uv]
        foot = [lerp(0.55, 1.0, smooth((q[1] - ground_at(q[0], q[2])) / (0.7 * r))) for q in p]
        tt = [tuple(f_ * (np.array((0.96, 1.0, 1.0)) if not top or l_ < 0.6 else np.array((0.88, 0.94, 1.0)))) + (1.0,) for f_, l_ in zip(foot, lay)]
        tri(part, "cliff_snow" if top else rock, p, uv, [tuple(0.55 * fn + 0.45 * m_) for m_ in n_], tt)
    SOLID.append((x, z, r * 0.92, hgt * 2 * (1 - sink)))


SOLID = []
for k, (x, z, r, h, s, sn) in enumerate(ROCKS):
    boulder(x, z, r, h, 400 + k, s, bool(sn), squash=0.8 + 0.05 * (k % 6), count=17 if r > 140 else 12)
for k, (x, z, r, h) in enumerate(STACKS):
    boulder(x, z, r, h, 700 + k, 0.2, False, squash=0.9, count=14, rock="cliff")
g = np.random.default_rng(61)
line = WALK.exterior
k = 0
while (k := k + g.uniform(520, 1000)) < line.length:  # loose stones along the bank
    q = line.interpolate(k)
    d = np.array((q.x - 10000, 0.6 * (q.y - 10000)))
    d = d / np.linalg.norm(d) * g.uniform(45, 120)
    x, z = q.x + d[0], q.y + d[1]
    if WALK.distance(Point(x, z)) < 25 or PATH.distance(Point(x, z)) < 60 or EDGE.distance(Point(x, z)) < 110 or BROOK.distance(Point(x, z)) < 130 or any(math.dist((x, z), q_[:2]) < q_[2] + 60 for q_ in ROCKS):
        continue
    rr = g.uniform(32, 72)
    boulder(x, z, rr, rr * g.uniform(0.5, 0.75), int(k), 0.3, bool(g.random() < 0.3), squash=g.uniform(0.7, 1.1), count=8)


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


for k, (x, z, h) in enumerate(PINES):
    if EDGE.distance(Point(x, z)) < 40 or not VALLEY.contains(Point(x, z)):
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
    for r, chance in ((3, 0.24), (7, 0.42)):
        if g.random() < chance * (1 + 1.6 * fbm(CL[i, 2][0], CL[i, 2][2], 700)) and i not in (FALLCOL, FALLCOL - 1):
            s = g.uniform(0.3, 0.7)
            a = lerp(lerp(CL[i, r], CL[i + 1, r], s), lerp(CL[i, r + 1], CL[i + 1, r + 1], s), 0.55 if r == 3 else 0.25)
            wide = np.linalg.norm(CL[i, r + 1] - CL[i, r])
            if wide < 90:
                continue
            h = g.uniform(260, 420) if r == 3 else g.uniform(380, 640)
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


for k, (x, z, r, h) in enumerate([(9030, 11560, 58, 62), (11060, 9560, 50, 48), (9230, 9420, 44, 40), (10560, 12080, 52, 70)]):
    stump(x, z, r, h, 50 + k)

BLOCK = [Point(x, z).buffer(r + 30) for x, z, r, _ in SOLID]
NOPLANT = unary_union([PATH.buffer(10), PEN["hex"].buffer(-20), PEN["pond"].buffer(-25), PEN["aviary"], PEN["long"].buffer(-30), BROOK.buffer(70)]
                       + [Point(x, z).buffer(r) for x, z, r in ((9560, 10300, 250), (9480, 10080, 140), (9700, 9985, 140), (10430, 10830, 200), (10400, 10270, 130), (9530, 10985, 250), (10765, 11000, 150),
                                                                (10790, 10410, 190), (9990, 10560, 170), (9990, 10340, 130), (9350, 10470, 150))] + BLOCK)
KEEP = prep(VALLEY.buffer(-45).intersection(box(0, 0, 20000, 12560)).difference(NOPLANT))
plants = 0
spots = []
for src, step, off in ((PATH, 300, 55), (PEN["round"], 420, 35), (PEN["hex"], 380, 45), (PEN["pond"], 330, 40), (PEN["terraces"], 420, 45), (PEN["long"], 420, 40), (PEN["aviary"], 420, 40), (WALK, 300, 45)):
    for r in rings(src.buffer(off)):
        m = round(r.length / step)
        for k in range(m):
            q = r.interpolate((k + RNG.random()) / max(m, 1), normalized=True)
            spots.append((q.x + RNG.uniform(-30, 30), q.y + RNG.uniform(-30, 30)))
for _ in range(0):
    spots.append((RNG.uniform(7000, 13000), RNG.uniform(7200, 12700)))
for src, step, off in ((PATH, 215, 75), (PATH, 460, 150), (WALK, 260, 70), (WALK, 340, -40), (WALK, 520, -130), (PEN["round"], 300, 30), (PEN["hex"], 260, 46), (PEN["terraces"], 300, 40), (PEN["long"], 260, 42),
                       (PEN["long"], 420, -40), (PEN["pond"], 330, 36), (PEN["aviary"], 300, 45)):
    for r in rings(src.buffer(off)):
        m = round(r.length / step)
        spots += [(q.x + RNG.uniform(-35, 35), q.y + RNG.uniform(-35, 35)) for q in (r.interpolate((k + RNG.random()) / max(m, 1), normalized=True) for k in range(m))]
for x, z, r, *_ in ROCKS:
    spots += [(x + RNG.uniform(-1, 1) * r, z + r * RNG.uniform(0.9, 1.3)) for _ in range(2)]
for _ in range(700):  # drifts out in the meadow
    x, z = RNG.uniform(7000, 13000), RNG.uniform(7000, 12100)
    if fbm(x + 70, z + 900, 620) > 0.16:
        spots.append((x, z))
used = []
for x, z in spots:
    if not KEEP.contains(Point(x, z)) or any(abs(u[0] - x) < 160 and abs(u[1] - z) < 85 for u in used):
        continue
    w = weights(x, z)
    if w["snow"] > 0.2 or w["sand"] > 0.9 or w["rock"] > 0.55 or w["path"] > 0.25:
        continue
    used.append((x, z))
    y = ground_at(x, z) - 6
    u = RNG.random()
    col = np.clip(mood(x, z) * np.array((1, 1, 0.95)) * RNG.uniform(0.9, 1.08), 0, 1)
    c4 = (*col, 1.0)
    turn = RNG.normal(0, 0.28)  # the camera never turns: one card facing it is enough
    if u < 0.80:
        low = u < 0.52
        wd, hg = (RNG.uniform(180, 270), RNG.uniform(70, 102)) if low else (RNG.uniform(165, 240), RNG.uniform(88, 132))
        dx, dz = math.cos(turn) * wd / 2 * (1 if RNG.random() < 0.5 else -1), math.sin(turn) * wd / 2
        ya, yb = ground_at(x - dx, z - dz) - 6, ground_at(x + dx, z + dz) - 6
        v0, v1 = (0.51, 0.99) if low else (0.01, 0.49)
        foot = (*(col * np.array((0.74, 0.78, 0.70))), 1.0)
        quad("static_plants", "meadow_a", [(x - dx, ya, z - dz), (x + dx, yb, z + dz), (x + dx, yb + hg, z + dz), (x - dx, ya + hg, z - dz)], [(0.01, v0), (0.99, v0), (0.99, v1), (0.01, v1)],
             [(0, 1, 0)] * 4, [foot, foot, c4, c4], "plain")
    elif u < 0.88 and PATH.distance(Point(x, z)) > 130:
        s = RNG.uniform(95, 165)
        cross("static_plants", "bush_a", x, y - 0.2 * s, z, s * 1.25, s, turn, c4, 1, "plain")
    else:
        cross("static_plants", "grass_tuft_a", x, y, z, RNG.uniform(80, 120), RNG.uniform(50, 80), turn, c4, 1, "plain")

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
    return 0.5 + 0.5 * clamp(0.62 + 0.2 * facing + 0.030 * slope * (1 if math.cos(a + math.pi / 2) * -0.72 + math.sin(a + math.pi / 2) * 0.69 < 0 else -1))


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

# pale air over the feet of the far mountains; under half opacity, so a stage that drops low alphas simply shows none
for k in range(10):
    a0, a1 = 210 + 12 * k, 222 + 12 * k
    p = [on_sky(a0, -1, 16500), on_sky(a1, -1, 16500), on_sky(a1, 15, 16500), on_sky(a0, 15, 16500)]
    quad("water_e_haze", "snow", p, [(0, 0.1), (0.5, 0.1), (0.5, 0.5), (0, 0.5)], tint=[(0.90, 0.94, 0.98, 0.49)] * 2 + [(0.90, 0.94, 0.98, 0.0)] * 2, mode="sky")

# ------------------------------------------------------------------ faces nobody can see go away
ALLV, ALLF = [], []
for part in PARTS.values():
    if part.name.startswith("static_") and part.name != "static_plants":
        for t in part.tris:
            if not t[0].endswith("_a"):
                ALLF.append((len(ALLV), len(ALLV) + 1, len(ALLV) + 2))
                ALLV += [Vector(q) for q in t[1]]
ALL = BVHTree.FromPolygons(ALLV, ALLF)
EYES = []  # the town camera: 315 up, 620 south of a hunter, never turns, sees 45 degrees either side of -z
g = np.random.default_rng(11)
for x in range(6800, 13400, 190):
    for z in range(6700, 13200, 190):
        x1, z1 = x + g.uniform(-80, 80), z + g.uniform(-80, 80)
        if WALK.contains(Point(x1, z1)):
            EYES.append((x1, ground_at(x1, z1) + 315, z1 + 620))
EYES = np.array(EYES)


def seen(t):
    """Is any of it in the camera's sight, from either side (the stage is drawn without culling)?"""
    a, b, c = (np.array(q) for q in t[1])
    for i, j in ((.34, .33), (.9, .05), (.05, .9), (.05, .05), (.48, .48), (.48, .04), (.04, .48), (.2, .6), (.6, .2), (.2, .2)):
        s_ = a * i + b * j + c * (1 - i - j)
        d = s_ - EYES
        k_ = np.nonzero((d[:, 2] < -20) & (abs(d[:, 0]) < 1.1 * -d[:, 2] + 40) & (d[:, 1] < 0.36 * -d[:, 2] + 30))[0]
        for e_ in k_[np.argsort((d[k_] ** 2).sum(1) % 977)][:160]:
            way = Vector(d[e_])
            if ALL.ray_cast(Vector(EYES[e_]), way.normalized(), way.length - 4)[0] is None:
                return True
    return False


lost = 0
memo = {}
for part in PARTS.values():
    if part.name.startswith("static_") and part.name not in ("static_plants", "static_ground"):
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
# behind the camera's back: one plain sheet instead, should another camera ever turn that way
left = {t[1][k] for t in PARTS["static_cliffs"].tris for k in range(3)}
gone = [not any(tuple(map(float, CL[i, r])) in left for r in range(CL.shape[1])) for i in range(N)]
i = 0
while i < N:
    if not gone[i]:
        i += 1
        continue
    j = i
    while j + 1 < N and gone[j + 1] and j - i < 3:
        j += 1
    j = max(j, i + 1) if i + 1 < N else i
    for lo, hi, mat in ((0, 4, "cliff"), (4, 7, "cliff"), (7, 8, "snow")):
        p = [tuple(CL[k, r]) for k, r in ((i, lo), (j, lo), (j, hi), (i, hi))]
        quad("static_cliffs", mat, p, [(0, 0.1), (1.6, 0.1), (1.6, 1.1), (0, 1.1)], tint=[(0.9, 0.92, 0.95, 1.0)] * 4)
    i = j if j > i else i + 1

# ------------------------------------------------------------------ bake
SUN = Vector((-0.50, 0.78, 0.48)).normalized()
SUNC, SKYC, BOUNCE = np.array((0.58, 0.50, 0.34)), np.array((0.60, 0.68, 0.78)), np.array((0.22, 0.21, 0.18))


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
    sky = lerp(0.20, 1.0, min(1, sky))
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
    order = sorted({t[0] for t in tris}, key=lambda q: (LAYERS.index(q.removesuffix("_edge_t")) if q.removesuffix("_edge_t") in LAYERS else 99, q))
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


inner = WALK
wall("col_wall_valley", list(inner.exterior.coords)[:-1], -150, 1500, True)
k = 0
for x, z, r, h in SOLID:
    if not inner.intersects(Point(x, z).buffer(r)):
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
print("largest |uv|", round(uvm, 2), {(part.name, t[0]) for part in PARTS.values() for t in part.tris for q in t[2] if max(abs(q[0]), abs(1 - q[1])) > 1.9})
