#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds a complete Freedom Unite stage pack (.pac) from our own models, pictures and collision nodes.

  build_pack.py --models a.glb b.glb --textures dir --layout layout.json --out ranch.pac [--report]

Nothing of the game is read: every table of the pack is written by this folder's code. Sources of the formats: pmo.py,
tmh.py, hits.py and environment.py.

Nodes: `sky_*` (first mesh, no fog), `static_*`, `prop_*`, `water_*`, `col_floor_*`, `col_wall_*`. Materials `tex_<name>`
are `<name>.png`; `_a` is a cutout, `_t` translucent. A floor's footsteps follow a word of its node's name (FLOORS); a
wall whose name has a word of CAMERA_PASSES_WORDS does not stop the camera.

Two ways to share the meshes out (--host):
  216   for stage 216: its overlay draws meshes 0 (sky) to 4 of the first model, and meshes 0 and 1 of the second in ways of
        its own. Everything goes in the first model but the water, which the second has for itself: mesh 1 what runs (a
        node with a word of RUNNING_WORDS), mesh 2 what is still. `--ranch` (games/mhfu/host/ranch.cpp) gives the stage
        a list that scrolls both; without it the stage draws mesh 1 at a place of its own.
  free  props in the second model; the lists in <out>.draws.json must be given to the game.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import environment
import hits
import tmh
from glb import Part, read_glb
from pmo import Group, Mesh, align, write_pmo
from view import split_dropped, zones_of

LIMITS = {"terrain triangles": 5000, "props triangles": 6000, "model VRAM": 300_000, "textures": 270_000, "pack": 760_000}
HARD = {"model VRAM": 0x4E200, "pack": 800_768}  # what the game itself has room for, or has been seen to load
# Kinds of ground as the farm's and the village's floors use them over such textures (heard by nobody yet)
FLOORS = {"grass": 1, "straw": 1, "hay": 1, "dirt": 3, "mud": 3, "sand": 3, "path": 3, "rock": 3, "stone": 3, "snow": 6, "wood": 8, "jetty": 8}
PLAIN_FLOOR = 3
CAMERA_PASSES_WORDS = {"fence", "gate", "rail", "rails", "pen", "low", "prop", "round", "hex", "pond", "terraces", "long", "aviary"}
ALPHA_TEST = 0x80  # the stage draws nothing under this alpha
RUNNING_WORDS = {"brook", "stream", "fall", "falls"}
SKY, SOLID, CUTOUT, FADES, PROPS, RUNNING, STILL = "sky", "solid", "cutout", "fades", "props", "running water", "still water"


def words(name: str) -> set[str]:
    return set(re.split(r"[_.\-\s]+", name.lower()))


def texture_name(material: str) -> str:
    return re.sub(r"\.\d{3}$", "", material).removeprefix("tex_")


class Builder:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.warnings: list[str] = []
        self.parts: list[tuple[str, Part]] = [(Path(m).stem, p) for m in args.models for p in read_glb(m)]
        self.triangles = {"terrain triangles": 0, "props triangles": 0}  # as modelled, before any cut
        for source, p in self.parts:
            if not p.node.startswith("col_"):
                self.triangles["props triangles" if source.startswith("enclos") or p.node.startswith("prop_") else "terrain triangles"] += len(p.triangles)
        self.images: list[bytes] = []
        self.image_of: dict[str, int] = {}
        self.image_stats: dict[str, dict] = {}

    def warn(self, text: str) -> None:
        if text not in self.warnings:
            self.warnings.append(text)

    # --- textures ---

    def texture(self, part: Part) -> int:
        name = texture_name(part.material) or "plain"
        if name in self.image_of:
            return self.image_of[name]
        path = Path(self.args.textures) / f"{name}.png"
        if path.exists():
            image = Image.open(path)
        else:
            self.warn(f"no texture {name}.png: its material's plain colour")
            image = Image.new("RGBA", (32, 8), tuple(int(round(255 * c ** (1 / 2.2))) for c in part.base_color[:3]) + (255,))
        bits = self.args.bits.get(name)
        data, stats = tmh.encode_image(image, cutout=name.endswith("_a"), bits=bits)
        if name.endswith("_t") and np.asarray(image.convert("RGBA"))[..., 3].max() < ALPHA_TEST:
            self.warn(f"{name}.png: all of it has an alpha under {ALPHA_TEST}: the stage will not draw it")
        self.image_of[name] = len(self.images)
        self.images.append(data)
        self.image_stats[name] = stats
        return self.image_of[name]

    # --- models ---

    def role(self, part: Part) -> str:
        name, texture = part.node, texture_name(part.material)
        if name.startswith("sky_"):
            return SKY
        if name.startswith("water_") or texture.endswith("_t"):
            if not texture.startswith("water"):
                return FADES  # a ground that fades over another
            return RUNNING if words(name) & RUNNING_WORDS else STILL
        if name.startswith("prop_"):
            return PROPS
        if not name.startswith("static_"):
            self.warn(f"node {name}: unknown prefix, drawn as static_")
        return CUTOUT if texture.endswith("_a") else SOLID

    def models(self) -> tuple[bytes, bytes, dict]:
        by_role: dict[str, dict[int, list[Part]]] = {r: {} for r in (SKY, SOLID, CUTOUT, FADES, PROPS, RUNNING, STILL)}
        for _, part in self.parts:
            if part.node.startswith("col_"):
                continue
            for note in part.notes:
                self.warn(f"node {part.node}: {note}")
            if not np.isfinite(part.position).all() or not np.isfinite(part.uv).all():
                raise ValueError(f"node {part.node}: a coordinate is not a number")
            span = np.ptp(part.uv, axis=0).max() if len(part.uv) else 0
            if span > 64:
                self.warn(f"node {part.node} ({part.material}): UVs span {span:.0f} turns: coarse")
            by_role[self.role(part)].setdefault(self.texture(part), []).append(part)

        def mesh(role: str, used: list[int]) -> Mesh:
            out = Mesh(role, fog=role != SKY)
            for image, parts in by_role[role].items():
                if image not in used:
                    used.append(image)
                starts = np.cumsum([0] + [len(p.position) for p in parts])
                join = lambda key: np.concatenate([getattr(p, key) for p in parts])
                out.groups.append(Group(used.index(image), join("position"), join("uv"), join("color"),
                                        np.concatenate([p.triangles + s for p, s in zip(parts, starts)])))
            return out

        wide = self.args.colors == 8888
        empty = lambda name: Mesh(name)
        first: list[int] = []
        second: list[int] = []
        if self.args.host == "216":
            one = [mesh(r, first) for r in (SKY, SOLID, CUTOUT, PROPS, FADES)]  # the fades last: they lie over the rest
            two = [empty("host: sky layer"), mesh(RUNNING, second), mesh(STILL, second)]
            second = second or [0]
        else:
            one = [mesh(r, first) for r in (SKY, SOLID, CUTOUT, FADES)]
            two = [empty("host: sky layer"), mesh(RUNNING, second), mesh(STILL, second), mesh(PROPS, second)]
        draw = lambda k, m: {"type": 1, "flags": 6 if m.name == SKY else 0, "alpha_reference": ALPHA_TEST, "mesh": k, "what": m.name}
        self.draws = {"static": [draw(k, m) for k, m in enumerate(one)], "dynamic": [draw(k, m) for k, m in enumerate(two) if m.groups]}
        a, stats_a = write_pmo(one, first, wide)
        b, stats_b = write_pmo(two, second, wide)
        return a, b, {"static": stats_a, "dynamic": stats_b}

    # --- collision ---

    def collision(self) -> tuple[bytes, dict]:
        floors, walls, floor_flags, wall_flags = [], [], [], []
        for _, part in self.parts:
            if not part.node.startswith("col_"):
                continue
            t = part.position[part.triangles]
            normal = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            size = np.maximum(np.linalg.norm(normal, axis=1), 1e-9)
            up = normal[:, 1] / size
            named = words(part.node)
            if part.node.startswith("col_floor"):
                if (up < 0.05).any():
                    self.warn(f"node {part.node}: {(up < 0.05).sum()} floor triangles do not face up")
                kind = next((k for w, k in FLOORS.items() if w in named), PLAIN_FLOOR)
                floors.append(t)
                floor_flags += [kind << 8] * len(t)
            else:
                if (abs(up) > 0.02).any():
                    self.warn(f"node {part.node}: {(abs(up) > 0.02).sum()} wall triangles are not upright")
                if np.ptp(t[..., 1], axis=1).min() < 120:
                    self.warn(f"node {part.node}: a wall under 120 high")
                walls.append(t)
                wall_flags += [hits.CAMERA_PASSES if named & CAMERA_PASSES_WORDS else 0] * len(t)
        if not floors:
            raise ValueError("no col_floor_* node: a hunter would fall")
        join = lambda l: np.concatenate(l) if l else np.zeros((0, 3, 3))
        self.floor, self.walls = join(floors), join(walls)
        wall_file, wall_stats = hits.write_hits(self.walls, np.array(wall_flags, int))
        floor_file, floor_stats = hits.write_hits(self.floor, np.array(floor_flags, int))
        return package([wall_file, floor_file]), {"walls": wall_stats, "floor": floor_stats}

    def places(self, layout: dict) -> np.ndarray:
        """Where a hunter may stand, about every 50 units, on the ground."""
        cx, cz = layout["walkable"]["center"]
        flat, out, aside = self.floor[..., [0, 2]], [], np.random.default_rng(1)
        for gx in np.arange(cx - 3300, cx + 3301, 50.0):
            for gz in np.arange(cz - 3100, cz + 3201, 50.0):
                x, z = np.array([gx, gz]) + aside.uniform(-25, 25, 2)
                if (y := height_at(self.floor, flat, x, z)) is not None:
                    out.append((x, y, z))
        return np.array(out)

    def holes(self, layout: dict) -> list[list[float]]:
        """Points of the walkable oval with no floor under them, every 100 units."""
        cx, cz = layout["walkable"]["center"]
        found, flat = [], self.floor[..., [0, 2]]
        for x in np.arange(cx - 3000, cx + 3001, 100.0):
            for z in np.arange(cz - 2800, cz + 2801, 100.0):
                if ((x - cx) / 2900) ** 2 + ((z - cz) / 2700) ** 2 < 1 and height_at(self.floor, flat, x + 0.37, z + 0.53) is None:
                    found.append([x, z])
        return found


def height_at(floor: np.ndarray, flat: np.ndarray, x: float, z: float) -> float | None:
    a, b, c = flat[:, 0], flat[:, 1], flat[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    area = np.where(np.abs(area) < 1e-9, np.nan, area)
    u = ((x - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (z - a[:, 1])) / area
    v = ((b[:, 0] - a[:, 0]) * (z - a[:, 1]) - (x - a[:, 0]) * (b[:, 1] - a[:, 1])) / area
    inside = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
    if not inside.any():
        return None
    y = floor[:, 0, 1] + u * (floor[:, 1, 1] - floor[:, 0, 1]) + v * (floor[:, 2, 1] - floor[:, 0, 1])
    return float(y[inside].max())


def package(files: list[bytes]) -> bytes:
    """u32 count, then (offset, size) of each file, 16-byte aligned."""
    out = bytearray(align(4 + 8 * len(files)))
    struct.pack_into("<I", out, 0, len(files))
    for k, data in enumerate(files):
        struct.pack_into("<2I", out, 4 + 8 * k, len(out), len(data))
        out += data.ljust(align(len(data)), b"\0")
    return bytes(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--textures", required=True)
    ap.add_argument("--layout", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--host", choices=("216", "free"), default="216")
    ap.add_argument("--colors", type=int, choices=(4444, 8888), default=4444, help="the vertices' colours (8888: 4 bytes more each)")
    ap.add_argument("--bits", nargs="*", default=[], metavar="NAME=4|8", help="force a texture's palette")
    ap.add_argument("--no-split", action="store_true", help="leave the triangles the GE would drop beside the camera (view.py)")
    ap.add_argument("--report", action="store_true", help="what the pack costs, against the budget")
    ap.add_argument("--allow-over", action="store_true", help="only refuse what the game itself cannot take")
    args = ap.parse_args()
    args.bits = {k: int(v) for k, v in (b.split("=") for b in args.bits)}
    layout = json.loads(Path(args.layout).read_text())

    b = Builder(args)
    collision, hit_stats = b.collision()
    zones = zones_of(layout)
    if not args.no_split:
        was, added, left = split_dropped([p for _, p in b.parts if not p.node.startswith("col_")], b.places(layout), zones)
        print(f"{was} triangles too large beside the camera: {added} added by cutting them, {left} left")
        if left:
            b.warn(f"{left} triangles may vanish when the camera is beside them")
    static, dynamic, model_stats = b.models()
    textures = tmh.write_tmh(b.images)
    pack = package([static, textures, dynamic, environment.light_and_fog(), environment.camera(zones), collision])
    pack = pack.ljust(align(len(pack), 2048), b"\0")
    if holes := b.holes(layout):
        b.warn(f"{len(holes)} points of the valley have no floor, such as {holes[:6]}")

    used = b.triangles | {"model VRAM": model_stats["static"]["vram"] + model_stats["dynamic"]["vram"], "textures": len(textures), "pack": len(pack)}
    over = [f"{k}: {v:,} of {LIMITS[k]:,}" for k, v in used.items() if v > LIMITS[k]]
    fatal = [f"{k}: {used[k]:,}, and the game has room for {v:,}" for k, v in HARD.items() if used[k] > v]

    if args.report:
        for k, v in used.items():
            print(f"{k:18} {v:>9,} / {LIMITS[k]:>7,}  {100 * v / LIMITS[k]:5.1f} %{'  OVER' if v > LIMITS[k] else ''}")
        for which in ("static", "dynamic"):
            s = model_stats[which]
            print(f"{which}: {s['bytes']:,} bytes, {s['vertices']:,} vertices, {s['draws']:,} draws, {s['groups']} groups, scale {[round(v) for v in s['scale']]}")
            for m in s["meshes"]:
                print(f"   {m['name']:18} {m['triangles']:>6} triangles, {m['groups']} materials, UV scale {m['uv_scale']}")
        for name, s in hit_stats.items():
            print(f"{name}: {s}")
        for name, s in b.image_stats.items():
            print(f"   image {b.image_of[name]:2} {name:16} {s}")
    for w in b.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if fatal or (over and not args.allow_over):
        print("REFUSED, over budget: " + "; ".join(fatal or over), file=sys.stderr)
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pack)
    out.with_suffix(".draws.json").write_text(json.dumps({"host": args.host, **b.draws}, indent=1) + "\n")
    print(f"{out}: {len(pack):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
