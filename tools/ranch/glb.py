# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads and writes the little of glTF binary (.glb) the ranch's models use: triangles with positions, one UV set,
one colour set and named materials. glTF coordinates are the game's."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


@dataclass
class Part:
    """One primitive of a node, in world coordinates."""

    node: str
    material: str
    position: np.ndarray  # n x 3
    uv: np.ndarray  # n x 2
    color: np.ndarray  # n x 4, 0..1
    triangles: np.ndarray  # m x 3, counter-clockwise seen from the front
    base_color: tuple = (1.0, 1.0, 1.0, 1.0)
    notes: list = field(default_factory=list)


def _matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    m = np.eye(4)
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    turn = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m[:3, :3] = turn * np.array(node.get("scale", (1, 1, 1)), float)
    m[:3, 3] = node.get("translation", (0, 0, 0))
    return m


def read_glb(path: str | Path) -> list[Part]:
    data = Path(path).read_bytes()
    magic, version, _ = struct.unpack_from("<4sII", data)
    if magic != b"glTF" or version != 2:
        raise ValueError(f"{path}: not a glTF 2 binary file")
    at, doc, blob = 12, {}, b""
    while at < len(data):
        size, kind = struct.unpack_from("<I4s", data, at)
        body = data[at + 8 : at + 8 + size]
        if kind == b"JSON":
            doc = json.loads(body)
        elif kind == b"BIN\0":
            blob = body
        at += 8 + size
    if "KHR_draco_mesh_compression" in doc.get("extensionsRequired", []):
        raise ValueError(f"{path}: Draco compression is not supported")

    def accessor(index: int) -> np.ndarray:
        a = doc["accessors"][index]
        if "sparse" in a or "bufferView" not in a:
            raise ValueError(f"{path}: sparse accessors are not supported")
        view, dtype, width = doc["bufferViews"][a["bufferView"]], np.dtype(TYPES[a["componentType"]]), WIDTH[a["type"]]
        start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
        stride = view.get("byteStride", dtype.itemsize * width)
        out = np.ndarray((a["count"], width), dtype, blob, start, (stride, dtype.itemsize))
        if a.get("normalized"):
            return np.maximum(out.astype(float) / np.iinfo(dtype).max, -1.0)
        return out.copy()

    parts: list[Part] = []

    def visit(index: int, parent: np.ndarray) -> None:
        node = doc["nodes"][index]
        world = parent @ _matrix(node)
        if "mesh" in node:
            name = node.get("name", f"node{index}")
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4:
                    raise ValueError(f"{path}: {name} is not made of triangles")
                attrs = prim["attributes"]
                p = accessor(attrs["POSITION"]).astype(float) @ world[:3, :3].T + world[:3, 3]
                n, notes = len(p), []
                uv = accessor(attrs["TEXCOORD_0"]).astype(float) if "TEXCOORD_0" in attrs else np.zeros((n, 2))
                color = np.ones((n, 4))
                if "COLOR_0" in attrs:
                    c = accessor(attrs["COLOR_0"]).astype(float)
                    color[:, : c.shape[1]] = c
                elif not name.startswith("col_"):
                    notes.append("no COLOR_0")
                tri = accessor(prim["indices"]).reshape(-1, 3).astype(int) if "indices" in prim else np.arange(n).reshape(-1, 3)
                if np.linalg.det(world[:3, :3]) < 0:
                    tri = tri[:, ::-1]
                mat = doc["materials"][prim["material"]] if "material" in prim else {}
                base = tuple(mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", (1, 1, 1, 1)))
                parts.append(Part(name, mat.get("name", ""), p, uv, np.clip(color, 0, 1), tri, base, notes))
        for child in node.get("children", []):
            visit(child, world)

    for root in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        visit(root, np.eye(4))
    return parts


def write_glb(path: str | Path, parts: list[Part]) -> None:
    blob, views, accessors, meshes, nodes = bytearray(), [], [], [], []
    names = list(dict.fromkeys(p.material for p in parts))

    def put(array: np.ndarray, component: int, kind: str) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        raw = array.astype(np.dtype(TYPES[component])).tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw)})
        a = {"bufferView": len(views) - 1, "componentType": component, "count": len(array), "type": kind}
        if kind == "VEC3":
            a |= {"min": array.min(0).tolist(), "max": array.max(0).tolist()}
        accessors.append(a)
        blob.extend(raw)
        return len(accessors) - 1

    for p in parts:
        attributes = {"POSITION": put(p.position, 5126, "VEC3"), "TEXCOORD_0": put(p.uv, 5126, "VEC2"), "COLOR_0": put(p.color, 5126, "VEC4")}
        prim = {"attributes": attributes, "indices": put(p.triangles.reshape(-1, 1), 5125, "SCALAR"), "material": names.index(p.material)}
        meshes.append({"primitives": [prim]})
        nodes.append({"name": p.node, "mesh": len(meshes) - 1})
    blob.extend(b"\0" * (-len(blob) % 4))
    doc = {"asset": {"version": "2.0", "generator": "MHForever tools/ranch"}, "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
           "nodes": nodes, "meshes": meshes, "materials": [{"name": n} for n in names], "accessors": accessors,
           "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<I4s", len(text), b"JSON") + text
                           + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))
