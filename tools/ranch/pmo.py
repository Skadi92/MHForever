# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes PMO 1.0 models (Freedom Unite's stages) from nothing.

The format is as described by mhfu-blacksmith (https://github.com/vallode/mhfu-blacksmith, GPL-3.0-or-later:
`mhfu-extract/src/models/pmo.ts`, `pmo-write.ts`, `ge.ts`) and by svanheulen's mhff (GPL-3.0); this writer is our own.

File: header 0x40, meshes (0x18 each), vertex groups (0x10), material map (one byte a slot), bone palette (none here),
materials (0x10), then the display lists, each followed by its vertices and its indices, all aligned to 16 bytes. What
follows the display-list base is what the game copies to video memory.

What the game's drawing routine does with it (EU 0x0886171C and 0x08862E64):
  mesh flags   bit 31 set or the rest is ignored; 1 lighting, 2 fog, 4 blending by the ALPHA word that follows.
  material     its alpha must not be 0, or the group is skipped. With lighting off the vertices' colours are the shade.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

FOG, BLEND, VALID = 2, 4, 0x80000000
ALPHA_BLEND = 0xDF000032  # source alpha, one minus source alpha
UV_ONE = 0x8000
UV_MAX = 0xFFFF / UV_ONE


@dataclass
class Group:
    """The triangles of one material in a mesh."""

    material: int
    position: np.ndarray
    uv: np.ndarray
    color: np.ndarray
    triangles: np.ndarray


@dataclass
class Mesh:
    name: str
    groups: list[Group] = field(default_factory=list)
    fog: bool = True
    blend: int = ALPHA_BLEND


def align(n: int, to: int = 16) -> int:
    return -(-n // to) * to


def shift_uvs(uv: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """UVs are unsigned: moves each connected piece by whole turns so that it starts just above 0."""
    parent = list(range(len(uv)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in triangles:
        parent[root(b)] = root(a)
        parent[root(c)] = root(a)
    roots = np.array([root(i) for i in range(len(uv))])
    own, place = np.unique(roots, return_inverse=True)
    low = np.full((len(own), 2), np.inf)
    np.minimum.at(low, place.reshape(-1), uv)
    return np.maximum(uv - np.floor(low + 1e-6)[place.reshape(-1)], 0.0)


def strips(triangles: np.ndarray) -> tuple[list[list[int]], list[int]]:
    """Triangle strips (each starting on a front-facing triangle) and the indices of the triangles left alone."""
    faces = [tuple(int(i) for i in t) for t in triangles]
    edges: dict[tuple[int, int], list[int]] = {}
    for k, t in enumerate(faces):
        for i in range(3):
            edges.setdefault((t[i], t[(i + 1) % 3]), []).append(k)
    used = [False] * len(faces)

    def follow(k: int, turn: int) -> tuple[list[int], list[int]]:
        t = faces[k]
        run, mine = [t[turn], t[(turn + 1) % 3], t[(turn + 2) % 3]], [k]
        taken = {k}
        while True:
            p, q = run[-2], run[-1]
            edge = (p, q) if len(run) % 2 == 0 else (q, p)
            following = next((n for n in edges.get(edge, ()) if not used[n] and n not in taken), None)
            if following is None:
                return run, mine
            run.append(next(v for v in faces[following] if v not in edge))
            mine.append(following)
            taken.add(following)

    def neighbours(k: int) -> int:
        t = faces[k]
        return sum(bool(edges.get((t[(i + 1) % 3], t[i]))) for i in range(3))

    out: list[list[int]] = []
    single: list[int] = []
    for k in sorted(range(len(faces)), key=neighbours):
        if used[k]:
            continue
        run, mine = max((follow(k, turn) for turn in range(3)), key=lambda r: len(r[1]))
        if len(mine) < 3:
            used[k] = True
            single.extend(faces[k])
            continue
        for n in mine:
            used[n] = True
        out.append(run)
    return out, single


def _vertices(group: Group, scale: np.ndarray, uv_scale: np.ndarray, wide: bool) -> tuple[np.ndarray, np.ndarray, int]:
    """The group's vertices as the GE reads them, without repeats, its triangles among them, and their type."""
    position = np.clip(np.rint(group.position / scale * 0x7FFF), -0x7FFF, 0x7FFF).astype("<i2")
    uv = np.clip(np.rint(group.uv / uv_scale * UV_ONE), 0, 0xFFFF).astype("<u2")
    if wide:
        color = (np.rint(group.color * 255).astype("<u4") << np.array([0, 8, 16, 24], "<u4")).sum(1).astype("<u4")
        layout, vtype = [("uv", "<u2", 2), ("c", "<u4"), ("p", "<i2", 3), ("pad", "<u2")], 0x11E
    else:
        color = (np.rint(group.color * 15).astype("<u4") << np.array([0, 4, 8, 12], "<u4")).sum(1).astype("<u2")
        layout, vtype = [("uv", "<u2", 2), ("c", "<u2"), ("p", "<i2", 3)], 0x11A
    rows = np.zeros(len(position), np.dtype(layout))
    rows["uv"], rows["c"], rows["p"] = uv, color, position
    used = np.unique(group.triangles)
    raw = rows[used].view(np.dtype((np.void, rows.dtype.itemsize)))
    _, first, inverse = np.unique(raw, return_index=True, return_inverse=True)
    place = np.zeros(len(rows), int)
    place[used] = inverse.reshape(-1)
    t = place[group.triangles]
    whole = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
    return rows[used][first], t[whole], vtype


def _display_list(group: Group, scale: np.ndarray, uv_scale: np.ndarray, wide: bool, stats: dict) -> tuple[bytes, int, int]:
    """The group's commands, vertices and indices, and where the last two start."""
    rows, triangles, vtype = _vertices(group, scale, uv_scale, wide)
    runs, single = strips(triangles)
    flat = [i for run in runs for i in run] + single
    order = list(dict.fromkeys(flat))  # vertices in the order the draws meet them
    place = np.zeros(len(rows), int)
    place[order] = np.arange(len(order))
    rows = rows[order]
    if len(rows) > 0xFFFF:
        raise ValueError(f"{len(rows)} vertices in one group; 65,535 at most")
    small = len(rows) <= 0x100
    most = 0xFFFF // 3 * 3
    prims = [(4, len(run)) for run in runs] + [(3, min(most, len(single) - at)) for at in range(0, len(single), most)]
    head = align((6 + len(prims) + 2) * 4)
    vertices, indices = rows.tobytes(), place[flat].astype("u1" if small else "<u2").tobytes()
    index_at = align(head + len(vertices))
    vtype |= 0x800 if small else 0x1000
    # ORIGIN, BASE, IADDR, VADDR, VTYPE, FFACE (counter-clockwise), the draws, OFFSETADDR, RET
    words = [0x14000000, 0x10000000, 0x02000000 | index_at, 0x01000000 | head, 0x12000000 | vtype, 0x9B000000]
    words += [0x04000000 | kind << 16 | count for kind, count in prims] + [0x13000000, 0x0B000000]
    out = struct.pack(f"<{len(words)}I", *words).ljust(head, b"\0") + vertices
    out = out.ljust(index_at, b"\0") + indices
    stats["triangles"] += len(triangles)
    stats["vertices"] += len(rows)
    stats["draws"] += len(prims)
    return out.ljust(align(len(out)), b"\0"), head, index_at


def write_pmo(meshes: list[Mesh], textures: list[int], wide_colors: bool = False) -> tuple[bytes, dict]:
    """`textures`: the image number of each material. Returns the file and what it costs."""
    groups = [g for m in meshes for g in m.groups]
    if len(meshes) > 0xFF or len(textures) > 0xFF:
        raise ValueError("at most 255 meshes and 255 materials in a model")
    points = np.concatenate([g.position for g in groups]) if groups else np.zeros((1, 3))
    scale = np.maximum(np.abs(points).max(0), 1.0)
    stats = {"triangles": 0, "vertices": 0, "draws": 0, "groups": len(groups), "scale": scale.tolist(), "meshes": []}
    mesh_rows, group_rows, slots, lists, first_group = b"", b"", b"", bytearray(), 0
    for mesh in meshes:
        uvs = [shift_uvs(g.uv, g.triangles) for g in mesh.groups]
        uv_scale = np.maximum(np.max([u.max(0) for u in uvs], axis=0) / UV_MAX, 1.0) if uvs else np.ones(2)
        materials = list(dict.fromkeys(g.material for g in mesh.groups))
        flags = VALID | BLEND | (FOG if mesh.fog else 0)
        mesh_rows += struct.pack("<2f2I4H", *uv_scale, flags, mesh.blend, len(materials), len(slots), len(mesh.groups), first_group)
        first_group += len(mesh.groups)
        slots += bytes(materials)
        before = stats["triangles"]
        for g, uv in zip(mesh.groups, uvs):
            body, vertices, indices = _display_list(Group(g.material, g.position, uv, g.color, g.triangles), scale, uv_scale, wide_colors, stats)
            at = len(lists)
            group_rows += struct.pack("<BBHIII", materials.index(g.material), 0, 0, at, at + vertices, at + indices)
            lists += body
        stats["meshes"].append({"name": mesh.name, "groups": len(mesh.groups), "triangles": stats["triangles"] - before,
                                "uv_scale": [round(float(v), 3) for v in uv_scale]})
    material_rows = b"".join(struct.pack("<4I", 0xFFFFFFFF, 0x00FFFFFF, t, 0) for t in textures)
    offsets, out = [], bytearray(0x40)
    for table in (mesh_rows, group_rows, slots, b"", material_rows):
        offsets.append(len(out))
        out += table.ljust(align(len(table)), b"\0")
    offsets.append(len(out))
    out += lists
    radius = float(np.linalg.norm(points, axis=1).max())
    struct.pack_into("<4s4sI4f2H6I", out, 0, b"pmo\0", b"1.0\0", len(out), radius, *scale, len(meshes), len(textures), *offsets)
    stats |= {"bytes": len(out), "vram": len(lists)}
    return bytes(out), stats
