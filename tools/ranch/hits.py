# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes HITS collision files: a grid of square cells on the ground, each with its list of triangles.

Layout from mhfu-blacksmith (`whetstone/src/patches/stage-hits.ts`, `village-chest.ts`, GPL-3.0-or-later) and its flags
from the notes of mhfu_model (`stage.py`, GPL-3.0). Header: "HITS", size, u32 cell x, z, cells x, z, origin x, z, then the
grid's and the triangles' offsets, counted from +8. Cell (x, z) is entry x * deep + z: the offset of its list, which
holds triangle offsets and ends with -1. A triangle is 0x38 bytes: flags, three corners, the normal
(second - first) x (third - first), and d with normal . p + d = 0.

Flags: byte 0 is the surface (an index in the stage overlay's table: 0, plain), byte 1 the kind of ground (its footsteps),
the upper half a mask: a question that shares a bit with it skips the triangle. The follow camera asks with bit 0 (its
sweeps use 0x8009 and 0x8001), so a fence with bit 0 should stop a hunter and not the camera.
"""
from __future__ import annotations

import struct

import numpy as np

CELL, CELLS = 500, 40
TRIANGLE = 0x38
CAMERA_PASSES = 0x00010000
MARGIN = 10.0


def cells_of(t: np.ndarray) -> list[int]:
    """The cells a triangle lies over, seen from above, with a margin."""
    p = t[:, [0, 2]]
    low = np.clip((p.min(0) - MARGIN) // CELL, 0, CELLS - 1).astype(int)
    high = np.clip((p.max(0) + MARGIN) // CELL, 0, CELLS - 1).astype(int)
    normals = [np.array([e[1], -e[0]]) for e in (p[1] - p[0], p[2] - p[1], p[0] - p[2]) if e.any()]
    out = []
    for x in range(low[0], high[0] + 1):
        for z in range(low[1], high[1] + 1):
            a, b = np.array([x, z]) * CELL - MARGIN, np.array([x + 1, z + 1]) * CELL + MARGIN
            corners = np.array([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]])
            if all((p @ n).max() >= (corners @ n).min() and (corners @ n).max() >= (p @ n).min() for n in normals):
                out.append(x * CELLS + z)
    return out


def write_hits(triangles: np.ndarray, flags: np.ndarray) -> tuple[bytes, dict]:
    """`triangles`: n x 3 x 3, counter-clockwise seen from the side they stop."""
    lists: list[list[int]] = [[] for _ in range(CELLS * CELLS)]
    if len(triangles) and (triangles[..., [0, 2]].min() < 0 or triangles[..., [0, 2]].max() > CELL * CELLS):
        raise ValueError(f"collision outside of 0..{CELL * CELLS}")
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    length = np.linalg.norm(normals, axis=1)
    whole = length > 1e-3
    triangles, flags, normals = triangles[whole], flags[whole], normals[whole] / length[whole, None]
    body = bytearray()
    for k, (t, flag, n) in enumerate(zip(triangles, flags, normals)):
        body += struct.pack("<I13f", int(flag), *t.reshape(-1), *n, -float(n @ t[0]))
        for cell in cells_of(t):
            lists[cell].append(k)
    at = 0x28 + 4 * len(lists)
    grid, listed = bytearray(), bytearray(b"\xff" * 4)  # every empty cell shares this end
    for cell in lists:
        grid += struct.pack("<I", (at + len(listed) if cell else at) - 8)
        if cell:
            listed += struct.pack(f"<{len(cell) + 1}I", *(k * TRIANGLE for k in cell), 0xFFFFFFFF)
    start = at + len(listed)
    out = struct.pack("<4s9I", b"HITS", start + len(body), CELL, CELL, CELLS, CELLS, 0, 0, 0x20, start - 8) + grid + listed + body
    return out, {"triangles": len(triangles), "longest_cell": max(map(len, lists)), "dropped": int((~whole).sum()), "bytes": len(out)}
