# Ground outlines of the six ranch pens, computed from layout.json.
# Shared by enclosures.py (fences) and anything that needs the same line.
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
import sys


def _resample(pts, step):
    """Closed polyline cut into nearly equal pieces, starting at pts[0]."""
    seg = [math.dist(a, b) for a, b in zip(pts, pts[1:] + pts[:1])]
    total = sum(seg)
    n = max(3, round(total / step))
    out, acc, i = [], 0.0, 0
    for k in range(n):
        want = total * k / n
        while acc + seg[i] < want:
            acc += seg[i]
            i += 1
        t = (want - acc) / seg[i]
        a, b = pts[i], pts[(i + 1) % len(pts)]
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def outline(pen):
    """List of (x, z) of the closed fence line, counter-clockwise in the (x, z) plane, corners kept."""
    cx, _, cz = pen["center"]
    gx, _, gz = pen["gate"]
    kind = pen["id"]
    if "outline" in pen:
        return [tuple(p) for p in pen["outline"]]
    if kind == "round":
        r = pen["radius"]
        return [(cx + r * math.cos(a), cz + r * math.sin(a)) for a in (math.tau * k / 64 for k in range(64))]
    if kind == "hex":
        r = pen["radius"]
        return [(cx + r * math.cos(a), cz + r * math.sin(a)) for a in (math.radians(30 + 60 * k) for k in range(6))]
    if kind == "aviary":
        r = pen["radius"] / math.cos(math.pi / 8)
        return [(cx + r * math.cos(a), cz + r * math.sin(a)) for a in (math.radians(22.5 + 45 * k) for k in range(8))]
    if kind == "pond":
        hx, hz = pen["extent"][0] / 2, pen["extent"][1] / 2
        ga = math.atan2(gz - cz, gx - cx)
        gr = math.hypot(gz - cz, gx - cx)

        def radius(a):
            r = 1 / math.hypot(math.cos(a) / hx, math.sin(a) / hz)
            d = math.remainder(a - math.radians(108), math.tau)
            return r * (1 - 0.34 * math.exp(-(d / 0.42) ** 2))

        fix = gr / radius(ga)
        pts = []
        for k in range(96):
            a = math.tau * k / 96
            d = math.remainder(a - ga, math.tau)
            r = radius(a) * (1 + (fix - 1) * math.exp(-(d / 0.5) ** 2))
            pts.append((cx + r * math.cos(a), cz + r * math.sin(a)))
        return pts
    if kind == "terraces":
        hx, hz = pen["extent"][0] / 2, pen["extent"][1] / 2
        rel = [(0.40, -1.0), (1.0, 0.18), (0.10, 1.0), (-0.96, 0.85), (-1.04, -0.05)]
        pts = [(cx + u * hx, cz + v * hz) for u, v in rel]
        # slide the gate edge so that it passes exactly through the gate
        (x0, z0), (x1, z1) = pts[3], pts[4]
        t = (gz - z0) / (z1 - z0)
        d = gx - (x0 + (x1 - x0) * t)
        pts[3], pts[4] = (x0 + d, z0), (x1 + d, z1)
        return pts
    if kind == "long":
        hx, hz = pen["extent"][0] / 2, pen["extent"][1] / 2
        r = 300
        pts = []
        for qx, qz, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
            for k in range(4):
                a = math.radians(a0 + 30 * k)
                pts.append((cx + qx * (hx - r) + r * math.cos(a), cz + qz * (hz - r) + r * math.sin(a)))
        return pts
    raise ValueError(kind)


if __name__ == "__main__":
    layout = json.load(open(sys.argv[1]))
    data = {p["id"]: [[round(x, 1), round(z, 1)] for x, z in outline(p)] for p in layout["enclosures"]}
    json.dump(data, open(sys.argv[2], "w"))
    for k, v in data.items():
        print(k, len(v), round(sum(math.dist(a, b) for a, b in zip(v, v[1:] + v[:1]))))
