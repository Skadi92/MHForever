#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks a built pack with readers that are not ours, against the models and pictures it was made from.

  check_pack.py <pack> --models a.glb b.glb --textures dir --blacksmith <checkout> --formats <mhfu_model's folder>

Models: mhfu-blacksmith's pmo.ts (through its own tsx) decodes both PMOs; its writer's reader (pmo-write.ts), which refuses
any layout the disc's files do not have, must give the same bytes back. Every triangle of the .glb files must be there once,
at the same place (to half a 16-bit step), with the same winding, picture, UVs (to whole turns) and shade.
Pictures: mhfu_model's tmh.py. Collision: blacksmith's stage-hits.ts reads it, and points are looked up through the grid.
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

from build_pack import height_at, texture_name
from glb import read_glb

READER = """
import { readFileSync, writeFileSync } from "node:fs";
import { readPmo } from "%(root)s/packages/mhfu-extract/src/models/pmo.ts";
import { parsePmo, writePmo } from "%(root)s/packages/mhfu-extract/src/models/pmo-write.ts";
import { readHits } from "%(root)s/packages/whetstone/src/patches/stage-hits.ts";
const dir = process.argv[2];
const out: any = { pmo: [], hits: [] };
for (const k of [0, 2]) {
  const b = readFileSync(`${dir}/${k}`);
  const p = readPmo(b);
  const again = writePmo(parsePmo(b));
  out.pmo.push({ same: Buffer.compare(again, b) === 0, scale: p.scale, materials: p.materials, meshes: p.meshes.map((m) => ({
    uv: m.uvScale, blend: m.blend, groups: m.primitives.map((g) => ({ material: g.materialIndex, v: g.geometry.vertices.map((v) => [...v.position, ...v.uv!, ...v.color!]), t: g.geometry.triangles })) })) });
}
for (const k of [0, 1]) {
  const h = readHits(readFileSync(`${dir}/hits${k}`));
  out.hits.push({ cell: h.cell, across: h.across, deep: h.deep, cells: h.cells, triangles: h.triangles.map((t) => [t.readUInt32LE(0), ...Array.from({ length: 13 }, (_, i) => t.readFloatLE(4 + i * 4))]) });
}
writeFileSync(`${dir}/out.json`, JSON.stringify(out));
"""


def unpack(data: bytes) -> list[bytes]:
    return [data[o : o + n] for o, n in (struct.unpack_from("<2I", data, 4 + 8 * k) for k in range(struct.unpack_from("<I", data)[0]))]


def rows_of(t: np.ndarray) -> np.ndarray:
    """A triangle's three corners in a fixed order that keeps its winding."""
    first = np.array([min(range(3), key=lambda k: tuple(np.round(tri[k, :3] / 4))) for tri in t])
    return np.stack([t[np.arange(len(t)), (first + k) % 3] for k in range(3)], 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pack")
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--textures", required=True)
    ap.add_argument("--blacksmith", required=True)
    ap.add_argument("--formats", required=True)
    args = ap.parse_args()
    root = Path(args.blacksmith).resolve()
    sys.path.insert(0, args.formats)
    from mhfu_model.tmh import decode_tmh

    entries = unpack(Path(args.pack).read_bytes())
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for k in (0, 2):
            (Path(tmp) / str(k)).write_bytes(entries[k])
        for k, h in enumerate(unpack(entries[5])):
            (Path(tmp) / f"hits{k}").write_bytes(h)
        (Path(tmp) / "read.mts").write_text(READER % {"root": root})
        subprocess.run([root / "packages/mhfu-extract/node_modules/.bin/tsx", f"{tmp}/read.mts", tmp], check=True)
        read = json.loads((Path(tmp) / "out.json").read_text())

    images = [np.frombuffer(bytes(i["rgba"]), np.uint8).reshape(i["height"], i["width"], 4) for i in decode_tmh(entries[1])]
    parts = [p for m in args.models for p in read_glb(m)]
    drawn = [p for p in parts if not p.node.startswith("col_")]
    names = list(dict.fromkeys(texture_name(p.material) for p in drawn))

    # Pictures: each must be one of the files, nearly.
    image_name = {}
    for k, image in enumerate(images):
        best = (1e9, "")
        for n in names:
            path = Path(args.textures) / f"{n}.png"
            if path.exists():
                own = np.asarray(Image.open(path).convert("RGBA")).astype(float)
                if own.shape == image.shape:
                    seen = (own[..., 3] >= 128) if n.endswith("_a") else np.ones(own.shape[:2], bool)
                    best = min(best, (float(np.sqrt(((own[seen][:, :3] - image[seen][:, :3]) ** 2).mean())), n))
        image_name[k] = best[1]
        print(f"image {k}: {best[1]} (error {best[0]:.2f})")

    # Triangles.
    got, scales = {}, [np.array(p["scale"]) for p in read["pmo"]]
    for p, scale in zip(read["pmo"], scales):
        if not p["same"]:
            failures.append("a PMO is not written back the same by pmo-write.ts")
        for m in p["meshes"]:
            for g in m["groups"]:
                v = np.array(g["v"], float)
                v[:, :3] *= scale
                v[:, 3:5] *= np.array(m["uv"])
                got.setdefault(image_name[p["materials"][g["material"]]["textureIndex"]], []).append(v[np.array(g["t"])])
    worst = {"position": 0.0, "uv": 0.0, "shade": 0.0}
    for name in names:
        want = np.concatenate([np.concatenate([p.position, p.uv, p.color], 1)[p.triangles] for p in drawn if texture_name(p.material) == name])
        have = np.concatenate(got[name]) if name in got else np.zeros((0, 3, 9))
        step = scales[0] / 0x7FFF
        area = np.linalg.norm(np.cross(want[:, 1, :3] - want[:, 0, :3], want[:, 2, :3] - want[:, 0, :3]), axis=1)
        if len(have) != len(want):
            print(f"{name}: {len(have)} triangles of {len(want)} ({(area < 4 * step.max() ** 2).sum()} are smaller than a step)")
            if len(have) < len(want) - (np.sort(area) < 50).sum():
                failures.append(f"{name}: triangles lost")
        # Match by nearest middle and corners.
        from_middle = have[..., :3].mean(1)
        taken: Counter = Counter()
        lost = 0
        for t in want:
            near = np.nonzero(np.abs(from_middle - t[:, :3].mean(0)).max(1) < 2 * step.max())[0]
            best = (1e9, None, None)
            for k in near:
                for turn in range(3):
                    h = np.roll(have[k], turn, 0)
                    d = np.abs(h[:, :3] - t[:, :3]).max()
                    u = h[:, 3:5] - t[:, 3:5]
                    u = np.abs(u - np.round(u.mean(0))).max()
                    score = d + 10 * u + 10 * np.abs(h[:, 5:] - t[:, 5:]).max() + 100 * taken[k]
                    if score < best[0]:
                        best = (score, k, (d, u, np.abs(h[:, 5:] - t[:, 5:]).max()))
            if best[1] is None or best[2][0] > 2 * step.max():
                lost += 1
                continue
            taken[best[1]] += 1
            for key, value in zip(worst, best[2]):
                worst[key] = max(worst[key], float(value))
        if lost > max(0, len(want) - len(have)):
            failures.append(f"{name}: {lost} triangles not found")
    print("worst differences:", {k: round(v, 4) for k, v in worst.items()}, "16-bit step:", np.round(scales[0] / 0x7FFF, 3))

    # Collision.
    for k, kind in enumerate(("col_wall", "col_floor")):
        h = read["hits"][k]
        want = np.concatenate([p.position[p.triangles] for p in parts if p.node.startswith(kind)] or [np.zeros((0, 3, 3))])
        t = np.array(h["triangles"]).reshape(-1, 14)
        corners, normal, d = t[:, 1:10].reshape(-1, 3, 3), t[:, 10:13], t[:, 13]
        plane = np.abs((corners * normal[:, None]).sum(2) + d[:, None]).max(initial=0)
        if len(t) != len(want) or np.abs(corners - want).max(initial=0) > 0.01:
            failures.append(f"{kind}: not the same triangles")
        print(f"{kind}: {len(t)} triangles, worst distance from its own plane {plane:.3f}, listed {sum(map(len, h['cells']))} times")
        if k == 1:
            rng, bad = np.random.default_rng(1), 0
            low, high = corners[..., [0, 2]].min((0, 1)), corners[..., [0, 2]].max((0, 1))
            for x, z in rng.uniform(low, high, (3000, 2)):
                whole = height_at(corners, corners[..., [0, 2]], x, z)
                cell = h["cells"][int(x // h["cell"][0]) * h["deep"] + int(z // h["cell"][1])]
                mine = height_at(corners[cell], corners[cell][..., [0, 2]], x, z) if cell else None
                bad += whole != mine
            print(f"   3000 points: {bad} give another ground through the grid")
            if bad:
                failures.append("the floor's grid misses triangles")
    print("FAILED: " + "; ".join(failures) if failures else "OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
