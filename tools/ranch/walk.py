#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Walks a hunter everywhere he can go from the entrance, on the collision nodes alone, and says what is wrong.

  walk.py --models a.glb b.glb --layout layout.json [--picture map.png]

A hunter is a disc of 48 units (measured in game: he stops 48 from a wall); only the side a wall faces stops him. Says: pens
he can get into, gates he cannot reach, steps of the ground higher than STEP, places with no floor he can step to, and the
places where the town camera (which goes through everything) has something drawn between it and all of him.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from build_pack import height_at
from glb import Part, read_glb
from view import Zone, zone_at, zones_of

RADIUS, GRID, STEP = 48.0, 25.0, 40.0


def hidden(parts: list[Part], places: list[tuple[float, float, float]], zones: list[Zone]) -> tuple[list[tuple[float, float]], Counter]:
    """The places a hunter cannot be seen from the camera at all, and what is in the way."""
    drawn = [p for p in parts if not p.node.startswith(("col_", "sky_"))]
    t = np.concatenate([p.position[p.triangles] for p in drawn])
    owner = np.concatenate([[k] * len(p.triangles) for k, p in enumerate(drawn)])
    a, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    out, blame = [], Counter()
    for x, y, z in places:
        foot = np.array([x, y, z])
        eye = foot + zone_at(zones, x, z).eye
        names = []
        for up in (40, 100, 160):  # feet, chest, head
            ray = foot + [0, up, 0] - eye
            h = np.cross(ray, e2)
            d = (e1 * h).sum(1)
            d = np.where(np.abs(d) < 1e-9, np.nan, d)
            s = eye - a
            q = np.cross(s, e1)
            u, v, far = (s * h).sum(1) / d, (ray * q).sum(1) / d, (e2 * q).sum(1) / d
            names.append({drawn[k].node for k in owner[(u >= 0) & (v >= 0) & (u + v <= 1) & (far > 0) & (far < 0.97)]})
        if all(names):
            out.append((x, z))
            blame.update(set.union(*names))
    return out, blame


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--layout", required=True)
    ap.add_argument("--picture")
    args = ap.parse_args()
    layout = json.loads(Path(args.layout).read_text())
    parts = [p for m in args.models for p in read_glb(m)]
    floor = np.concatenate([p.position[p.triangles] for p in parts if p.node.startswith("col_floor")])
    flat = floor[..., [0, 2]]
    walls, names = [], []
    for p in parts:
        if p.node.startswith("col_wall"):
            for t in p.position[p.triangles]:
                n = np.cross(t[1] - t[0], t[2] - t[0])[[0, 2]]
                ends = t[:, [0, 2]]
                i, j = max(((0, 1), (1, 2), (0, 2)), key=lambda e: np.linalg.norm(ends[e[0]] - ends[e[1]]))
                if np.linalg.norm(n) > 1e-6:
                    walls.append((*ends[i], *ends[j], *(n / np.linalg.norm(n)), t[:, 1].min(), t[:, 1].max()))
                    names.append(p.node)
    w = np.array(walls)
    low, size = np.array([6000.0, 6000.0]), 8000.0
    count = int(size / GRID)
    at = lambda c: low + (np.array(c) + 0.5) * GRID
    ground: dict[tuple[int, int], float | None] = {}

    def height(c):
        if c not in ground:
            ground[c] = height_at(floor, flat, *at(c))
        return ground[c]

    def stopped(c, y) -> bool:
        """Is the disc, here, over a wall it is in front of?"""
        p = at(c)
        a, d = w[:, :2], w[:, 2:4] - w[:, :2]
        k = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0, 1)
        away = p - (a + d * k[:, None])
        return bool(((np.hypot(*away.T) < RADIUS) & ((away * w[:, 4:6]).sum(1) > -1e-6) & (w[:, 6] < y + 100) & (w[:, 7] > y + 20)).any())

    start = tuple(int(v) for v in (np.array(layout["entrance"]["pos"])[[0, 2]] - low) // GRID)
    seen, queue, falls, steps = {start}, deque([start]), set(), {}
    while queue:
        c = queue.popleft()
        y = height(c)
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (c[0] + dx, c[1] + dz)
            if n in seen or not (0 <= n[0] < count and 0 <= n[1] < count):
                continue
            h = height(n)
            if h is None:
                if not stopped(n, y):
                    falls.add(n)
                continue
            if stopped(n, h):
                continue
            if abs(h - y) > STEP:
                steps[n] = h - y
            seen.add(n)
            queue.append(n)
    print(f"{len(seen) * GRID * GRID / 1e6:.1f} million square units to walk on, heights {min(ground[c] for c in seen):.0f} to {max(ground[c] for c in seen):.0f}")
    far = lambda cells: [tuple(int(v) for v in at(c)) for c in sorted(cells)[:: max(1, len(cells) // 8)]]
    print(f"places without floor he can step to: {len(falls)}", far(falls) if falls else "")
    print(f"steps over {STEP:.0f}: {len(steps)}", [(p, round(steps[c])) for p, c in ((tuple(int(v) for v in at(c)), c) for c in sorted(steps)[:: max(1, len(steps) // 8)])] if steps else "")
    for pen in layout["enclosures"]:
        middle = tuple(int(v) for v in (np.array(pen["center"])[[0, 2]] - low) // GRID)
        gate = np.array(pen["gate"])[[0, 2]]
        near = min((np.hypot(*(at(c) - gate)) for c in seen), default=1e9)
        around = [(middle[0] + a, middle[1] + b) for a in range(-4, 5) for b in range(-4, 5)]
        print(f"{pen['id']:9} {'CAN BE ENTERED' if any(c in seen for c in around) else 'closed'}, a hunter gets to {near:.0f} from its gate")
    item = np.array(layout["item_box"]["pos"])[[0, 2]]
    print(f"Item Box: a hunter gets to {min(np.hypot(*(at(c) - item)) for c in seen):.0f} from its middle")
    some = [c for c in seen if c[0] % 3 == 0 and c[1] % 3 == 0]
    unseen, blame = hidden(parts, [(at(c)[0], ground[c], at(c)[1]) for c in some], zones_of(layout))
    print(f"hidden from the camera: {len(unseen)} of {len(some)} places; in the way: " + ", ".join(f"{n} {k}" for n, k in blame.most_common(12)))
    if args.picture:
        image = Image.new("RGB", (count * 3, count * 3), (30, 30, 40))
        d = ImageDraw.Draw(image)
        for c in seen:
            d.rectangle((c[0] * 3, c[1] * 3, c[0] * 3 + 2, c[1] * 3 + 2), fill=(70, 130, 70))
        for p in unseen:
            x, z = ((np.array(p) - low) / GRID * 3).tolist()
            d.rectangle((x - 4, z - 4, x + 4, z + 4), fill=(200, 90, 60))
        for c in falls:
            d.rectangle((c[0] * 3, c[1] * 3, c[0] * 3 + 2, c[1] * 3 + 2), fill=(255, 0, 0))
        for c in steps:
            d.rectangle((c[0] * 3, c[1] * 3, c[0] * 3 + 2, c[1] * 3 + 2), fill=(255, 200, 0))
        for row, name in zip(w, names):
            a, b = ((row[:2] - low) / GRID * 3).tolist(), ((row[2:4] - low) / GRID * 3).tolist()
            d.line((*a, *b), fill=(230, 230, 230) if "pen" in name or "gate" in name else (120, 170, 255))
        image.save(args.picture)


if __name__ == "__main__":
    main()
