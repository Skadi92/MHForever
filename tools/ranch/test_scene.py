#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes the converter's test scene: test_scene.py <folder> writes scene.glb and its textures (own pictures, drawn here).

Near the entrance of layout.json, facing -z: a checker ground with a step, boxes, a netting fence (cutout), a wall, a pond,
a gradient sky, and a pair of one-sided signs, one turned to the hunter and one away, which tells whether the game culls.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from glb import Part, write_glb

X, Z = 10000.0, 12300.0


def quads(node: str, texture: str, corners: list, uvs: list, colors: list) -> Part:
    """Quads of four corners each, counter-clockwise from the front."""
    n = len(corners)
    triangles = np.array([[0, 1, 2], [0, 2, 3]])[None] + 4 * np.arange(n)[:, None, None]
    return Part(node, f"tex_{texture}", np.array(corners, float).reshape(-1, 3), np.array(uvs, float).reshape(-1, 2),
                np.array(colors, float).reshape(-1, 4), triangles.reshape(-1, 3))


def upright(a, b, low, high):
    """A quad over the line a-b, its front on the right-hand side going from a to b ... seen from above with z down."""
    return [(a[0], low, a[1]), (b[0], low, b[1]), (b[0], high, b[1]), (a[0], high, a[1])]


def grid(node, texture, x0, z0, x1, z1, step, height, tile, shade=lambda x, z: 1.0):
    corners, uvs, colors = [], [], []
    for x in np.arange(x0, x1, step):
        for z in np.arange(z0, z1, step):
            q = [(x, z + step), (x + step, z + step), (x + step, z), (x, z)]
            corners.append([(a, height(a, b), b) for a, b in q])
            uvs.append([(a / tile, b / tile) for a, b in q])
            colors.append([(shade(a, b),) * 3 + (1.0,) for a, b in q])
    return quads(node, texture, corners, uvs, colors)


def box(node, texture, x, z, w, d, h, y=0.0):
    c = [(x - w / 2, z + d / 2), (x + w / 2, z + d / 2), (x + w / 2, z - d / 2), (x - w / 2, z - d / 2)]
    corners = [upright(c[k], c[(k + 1) % 4], y, y + h) for k in range(4)] + [[(p[0], y + h, p[1]) for p in c]]
    shades = [1.0, 0.8, 0.55, 0.7, 1.0]
    face = [(0, 1), (1, 1), (1, 0), (0, 0)]
    return quads(node, texture, corners, [face] * 5, [[(s, s, s, 1)] * 4 for s in shades])


def pictures(folder: Path) -> None:
    checker = Image.new("RGB", (128, 128), (150, 140, 110))
    d = ImageDraw.Draw(checker)
    d.rectangle((64, 0, 127, 63), fill=(110, 130, 80))
    d.rectangle((0, 64, 63, 127), fill=(110, 130, 80))
    d.rectangle((0, 0, 127, 127), outline=(60, 50, 40), width=2)
    d.polygon([(24, 50), (32, 10), (40, 50)], fill=(200, 60, 40))  # an arrow, pointing to the picture's top
    checker.save(folder / "test_checker.png")
    wood = Image.new("RGB", (64, 64), (140, 95, 55))
    d = ImageDraw.Draw(wood)
    for k in range(4):
        d.rectangle((k * 16, 0, k * 16 + 13, 63), fill=(160 + 8 * k, 110 + 5 * k, 65))
    d.ellipse((20, 20, 28, 28), fill=(90, 55, 30))
    wood.save(folder / "test_wood.png")
    net = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(net)
    for k in range(-64, 65, 16):
        d.line((k, 0, k + 64, 64), fill=(190, 160, 110, 255), width=3)
        d.line((k + 64, 0, k, 64), fill=(190, 160, 110, 255), width=3)
    d.rectangle((0, 0, 63, 5), fill=(120, 80, 45, 255))
    net.save(folder / "test_net_a.png")
    sign = Image.new("RGB", (64, 64), (230, 220, 190))
    d = ImageDraw.Draw(sign)
    d.rectangle((0, 0, 63, 63), outline=(150, 30, 30), width=4)
    d.line((16, 10, 16, 52, 46, 52), fill=(30, 30, 120), width=8)  # an L: seen turned round, it is a J
    sign.save(folder / "test_sign.png")
    y = np.linspace(0, 1, 128)[:, None, None]
    sky = np.array([70, 120, 200]) * (1 - y) + np.array([215, 230, 245]) * y
    Image.fromarray(np.broadcast_to(sky, (128, 128, 3)).astype(np.uint8)).save(folder / "test_sky.png")
    Image.new("RGBA", (64, 64), (80, 140, 170, 170)).save(folder / "test_water_t.png")


def main() -> None:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    pictures(folder)
    step = lambda x, z: 60.0 if x >= 10800 else 0.0
    flat = lambda x, z: 0.0
    shade = lambda x, z: 0.8 + 0.2 * np.cos(x / 700) * np.cos(z / 700)
    parts = [grid("static_ground", "test_checker", 6500, 6500, 10800, 13500, 430 / 1, flat, 500, shade),
             grid("static_step", "test_checker", 10800, 6500, 13500, 13500, 450, lambda x, z: 60.0, 500, shade),
             quads("static_riser", "test_wood", [upright((10800, 6500), (10800, 13500), 0, 60)], [[(0, 1), (70, 1), (70, 0), (0, 0)]], [[(.7, .7, .7, 1)] * 4])]
    # Sky: a dome with its front inside.
    corners, uvs = [], []
    ring = [(np.cos(a), np.sin(a)) for a in np.linspace(0, 2 * np.pi, 17)]
    for low, high in ((-8, 12), (12, 35), (35, 60), (60, 89.9)):
        for (c0, s0), (c1, s1) in zip(ring, ring[1:]):
            at = lambda c, s, e: (X + 20000 * c * np.cos(np.radians(e)), 20000 * np.sin(np.radians(e)), 10000 + 20000 * s * np.cos(np.radians(e)))
            corners.append([at(c0, s0, low), at(c1, s1, low), at(c1, s1, high), at(c0, s0, high)])
            v = lambda e: 0.99 - 0.98 * max(e, 0) / 90
            uvs.append([(0, v(low)), (.2, v(low)), (.2, v(high)), (0, v(high))])
    parts.append(quads("sky_dome", "test_sky", corners, uvs, [[(1, 1, 1, 1)] * 4] * len(corners)))
    parts += [box("prop_box_a", "test_wood", X - 500, Z - 900, 200, 200, 200), box("prop_box_b", "test_wood", X + 550, Z - 700, 150, 300, 120),
              box("static_tower", "test_checker", X - 1400, Z - 1800, 500, 500, 1500)]
    for k, (a, b) in enumerate((((X - 330, Z - 600), (X - 90, Z - 600)), ((X + 330, Z - 600), (X + 90, Z - 600)))):
        # One sign faces +z, to the hunter; the other faces -z, away from him.
        parts.append(quads(f"static_sign{k}", "test_sign", [upright(a, b, 20, 260)], [[(0, 1), (1, 1), (1, 0), (0, 0)]], [[(1, 1, 1, 1)] * 4]))
    parts.append(quads("static_fence", "test_net_a", [upright((X - 1200, Z - 1300), (X + 800, Z - 1300), 0, 160)],
                       [[(0, 1), (12, 1), (12, 0), (0, 0)]], [[(1, 1, 1, 1)] * 4]))
    parts.append(quads("static_wall", "test_wood", [upright((X + 800, Z - 1300), (X + 800, Z - 300), 0, 400)],
                       [[(0, 2), (5, 2), (5, 0), (0, 0)]], [[(.5, .5, .5, 1)] * 2 + [(1, 1, 1, 1)] * 2]))
    parts.append(grid("water_pond", "test_water_t", X - 900, Z - 500, X - 500, Z - 100, 200, lambda x, z: 8.0, 300))
    floor = [grid("col_floor_grass", "x", 6500, 6500, 10800, 13500, 430 / 1, flat, 500), grid("col_floor_wood", "x", 10800, 6500, 13500, 13500, 450, lambda x, z: 60.0, 500)]
    both = lambda a, b: [upright(a, b, -200, 800), upright(b, a, -200, 800)]
    edge = [(6600, 6600), (6600, 13400), (13400, 13400), (13400, 6600)]
    cliff = [upright(edge[(k + 1) % 4], edge[k], -500, 2000) for k in range(4)]
    plain = lambda node, c: quads(node, "x", c, [[(0, 0)] * 4] * len(c), [[(1, 1, 1, 1)] * 4] * len(c))
    signs = both((X - 330, Z - 600), (X - 90, Z - 600)) + both((X + 90, Z - 600), (X + 330, Z - 600))
    parts += floor + [plain("col_wall_cliff", cliff), plain("col_wall_fence", both((X - 1200, Z - 1300), (X + 800, Z - 1300))),
                      plain("col_wall_solid", both((X + 800, Z - 1300), (X + 800, Z - 300)) + signs)]
    write_glb(folder / "scene.glb", parts)
    print(folder / "scene.glb", sum(len(p.triangles) for p in parts), "triangles")


if __name__ == "__main__":
    main()
