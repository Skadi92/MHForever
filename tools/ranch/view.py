# SPDX-License-Identifier: GPL-3.0-or-later
"""The town camera's zones, and what the PSP's GE refuses to draw from them.

The GE draws in a space of 4096 x 4096 points round the screen and drops, whole, any triangle with a corner in front of the
near plane that falls outside of it: a large piece of ground with a corner beside the camera leaves a black hole (seen in
game). `split_dropped` finds those triangles from every place a hunter can stand, and cuts them (every triangle that shares
the cut edge is cut with it, so no crack opens).

layout.json may have "camera_zones": [{"area": [x0, z0, x1, z1], "eye": [x, y, z from the hunter], "look": height,
"view": degrees}], for places where the usual camera would be behind something. They must not overlap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from glb import Part

REACH = 20000  # the zones cover the whole collision grid
NEAR = 30.0
SCREEN = (480.0, 272.0)
GUARD = 1800.0  # 2048 in truth, either side of the screen's middle: the camera is never quite at the places tried
WIDER = 1.06  # the screen, for the same reason


@dataclass
class Zone:
    areas: list[tuple[float, float, float, float]]
    eye: tuple[float, float, float] = (0.0, 315.0, 620.0)  # behind one who comes in by the entrance, looking to -z
    look: float = 180.0
    view: float = 59.0


def _without(area, hole):
    """An area with a hole in it, as areas."""
    x0, z0, x1, z1 = area
    a0, b0, a1, b1 = max(x0, hole[0]), max(z0, hole[1]), min(x1, hole[2]), min(z1, hole[3])
    if a0 >= a1 or b0 >= b1:
        return [area]
    pieces = [(x0, z0, x1, b0), (x0, b1, x1, z1), (x0, b0, a0, b1), (a1, b0, x1, b1)]
    return [p for p in pieces if p[0] < p[2] and p[1] < p[3]]


def zones_of(layout: dict) -> list[Zone]:
    """The game leaves a zone only when the hunter is out of it: the valley's own has holes where the others are."""
    special = [Zone([tuple(map(float, z["area"]))], tuple(map(float, z["eye"])), float(z["look"]), float(z.get("view", 59))) for z in layout.get("camera_zones", [])]
    rest = [(0.0, 0.0, float(REACH), float(REACH))]
    for zone in special:
        rest = [piece for area in rest for piece in _without(area, zone.areas[0])]
    return special + [Zone(rest)]


def zone_at(zones: list[Zone], x: float, z: float) -> Zone:
    return next((k for k in zones if any(a[0] <= x <= a[2] and a[1] <= z <= a[3] for a in k.areas)), zones[-1])


def _axes(zone: Zone) -> tuple[np.ndarray, float]:
    """Rows right / up / forward of a zone's camera, which never turns, and points of the screen per unit at depth 1."""
    forward = np.array([0, zone.look, 0]) - np.array(zone.eye)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0, 1, 0])
    right /= np.linalg.norm(right)
    return np.array([right, np.cross(right, forward), forward]), SCREEN[1] / 2 / math.tan(math.radians(zone.view) / 2)


def _seen(corners: np.ndarray, focal: float) -> bool:
    """Is any of a triangle, in camera axes, on the screen?"""
    w, h = WIDER * SCREEN[0] / 2 / focal, WIDER * SCREEN[1] / 2 / focal
    poly = list(corners)
    for plane, offset in (((0, 0, 1), -NEAR), ((1, 0, w), 0), ((-1, 0, w), 0), ((0, 1, h), 0), ((0, -1, h), 0)):
        d = [float(np.dot(plane, p)) + offset for p in poly]
        out = []
        for k in range(len(poly)):
            n = (k + 1) % len(poly)
            if d[k] >= 0:
                out.append(poly[k])
            if (d[k] >= 0) != (d[n] >= 0):
                out.append(poly[k] + (poly[n] - poly[k]) * d[k] / (d[k] - d[n]))
        poly = out
        if len(poly) < 3:
            return False
    return True


def dropped(triangles: np.ndarray, hunters: np.ndarray, zones: list[Zone]) -> set[int]:
    """The triangles the GE would leave out although they are in view."""
    found: set[int] = set()
    points, corner = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    corner = corner.reshape(-1, 3)
    which = np.array([zones.index(zone_at(zones, h[0], h[2])) for h in hunters])
    for n, zone in enumerate(zones):
        axes, focal = _axes(zone)
        seen_from = ((hunters[which == n] + zone.eye) @ axes.T).astype(np.float32)
        at = (points @ axes.T).astype(np.float32)
        w, h = WIDER * SCREEN[0] / 2 / focal, WIDER * SCREEN[1] / 2 / focal
        for start in range(0, len(seen_from), 64):
            eyes = seen_from[start : start + 64]
            x, y, depth = (at[None, :, k] - eyes[:, None, k] for k in range(3))
            out = (depth > NEAR) & (np.maximum(np.abs(x), np.abs(y)) * focal > GUARD * depth)
            bad = out[:, corner].any(2)
            for beyond in (depth < NEAR, x > w * depth, -x > w * depth, y > h * depth, -y > h * depth):
                bad &= ~beyond[:, corner].all(2)  # all of it past one side of the screen
            if found:
                bad[:, list(found)] = False
            for e, k in np.argwhere(bad):
                if int(k) not in found and _seen(at[corner[k]].astype(float) - eyes[e], focal):
                    found.add(int(k))
    return found


def split_dropped(parts: list[Part], hunters: np.ndarray, zones: list[Zone], rounds: int = 16) -> tuple[int, int, int]:
    """Cuts the parts' triangles in place. Returns how many were dropped, how many triangles were added, how many are left."""
    first, added, bad = None, 0, set()
    key = lambda p: tuple(np.rint(p * 4).astype(int))
    for _ in range(rounds):
        whole = np.concatenate([p.position[p.triangles] for p in parts])
        bad = dropped(whole, hunters, zones)
        first = len(bad) if first is None else first
        if not bad:
            break
        cuts = set()
        for k in bad:
            t = whole[k]
            side = max(range(3), key=lambda i: np.linalg.norm(t[i] - t[(i + 1) % 3]))
            cuts.add(frozenset((key(t[side]), key(t[(side + 1) % 3]))))
        for part in parts:
            keys = [key(p) for p in part.position]
            position, uv, color, triangles, middles = [part.position], [part.uv], [part.color], [], {}
            count = len(part.position)

            def middle(a: int, b: int) -> int:
                nonlocal count
                pair = (min(a, b), max(a, b))
                if pair not in middles:
                    for store, own in ((position, part.position), (uv, part.uv), (color, part.color)):
                        store.append((own[[a]] + own[[b]]) / 2)
                    middles[pair] = count
                    count += 1
                return middles[pair]

            for t in part.triangles:
                # One cut edge at a time, the longest first; the halves then see to the others.
                todo = [(tuple(int(i) for i in t), {i: frozenset((keys[t[i]], keys[t[(i + 1) % 3]])) in cuts for i in range(3)})]
                while todo:
                    (a, b, c), cut = todo.pop()
                    marked = [i for i in range(3) if cut[i]]
                    if not marked:
                        triangles.append((a, b, c))
                        continue
                    v = (a, b, c)
                    i = marked[0]
                    p, q, r = v[i], v[(i + 1) % 3], v[(i + 2) % 3]
                    m = middle(p, q)
                    todo += [((p, m, r), {0: False, 1: False, 2: cut[(i + 2) % 3]}), ((m, q, r), {0: False, 1: cut[(i + 1) % 3], 2: False})]
            added += len(triangles) - len(part.triangles)
            part.position, part.uv, part.color = np.concatenate(position), np.concatenate(uv), np.concatenate(color)
            part.triangles = np.array(triangles, int).reshape(-1, 3)
    return first or 0, added, len(bad)
