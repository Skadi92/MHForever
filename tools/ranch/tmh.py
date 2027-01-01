# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes TMH 0.14 texture sets: images of 16 or 256 colours, swizzled, with 32-bit palettes.

Layout as documented by mhfu-blacksmith (`mhfu-extract/src/models/tmh.ts`, GPL-3.0-or-later) and by svanheulen's mhff
(GPL-3.0). Set: 16 bytes {".TMH0.14", count, 0}. Image: {its whole size, 0, 1, 1 if it has a palette}, then {size, 1,
format (4 or 5), u16 width, u16 height} and the pixels, then {size, 2, 3 (8888), entries} and the palette.
"""
from __future__ import annotations

import struct

import numpy as np
from PIL import Image


def clear_color(rgba: np.ndarray) -> np.ndarray:
    """Gives every clear pixel the mean colour of the solid ones beside a clear one: filtering then draws no dark edge,
    and the clear pixels take one entry of the palette."""
    solid = rgba[..., 3] >= 128
    if solid.all() or not solid.any():
        return rgba
    beside = solid & ~np.logical_and.reduce([np.roll(solid, step, axis) for axis in (0, 1) for step in (1, -1)])
    out = rgba.copy()
    out[~solid, :3] = np.rint(rgba[beside if beside.any() else solid][:, :3].mean(0))
    return out


def quantise(rgba: np.ndarray, colors: int) -> tuple[np.ndarray, np.ndarray, float]:
    """(indices, palette, root mean square error). Exact when the picture has no more colours than asked."""
    own, inverse, count = np.unique(rgba.reshape(-1, 4), axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    if len(own) <= colors:
        return inverse.reshape(rgba.shape[:2]), np.pad(own, ((0, colors - len(own)), (0, 0))), 0.0
    points, weight = own.astype(float), count.astype(float)
    # A colour matters as much as it is seen; alpha always does.
    space = np.concatenate([points[:, :3] * (0.15 + 0.85 * points[:, 3:] / 255), points[:, 3:] * 1.5], axis=1)
    boxes = [np.arange(len(own))]  # median cut, then a few rounds of k-means
    while len(boxes) < colors:
        spread = [((space[b].max(0) - space[b].min(0)).max() * weight[b].sum() ** 0.5 if len(b) > 1 else -1) for b in boxes]
        b = boxes.pop(int(np.argmax(spread)))
        axis = int(np.argmax(space[b].max(0) - space[b].min(0)))
        b = b[np.argsort(space[b, axis], kind="stable")]
        half = np.cumsum(weight[b])
        cut = int(np.clip(np.searchsorted(half, half[-1] / 2), 1, len(b) - 1))
        boxes += [b[:cut], b[cut:]]
    centre = np.array([np.average(space[b], axis=0, weights=weight[b]) for b in boxes])
    near = np.zeros(len(own), int)
    for _ in range(12):
        near = np.concatenate([((part[:, None] - centre[None]) ** 2).sum(2).argmin(1) for part in np.array_split(space, len(space) // 4096 + 1)])
        for k in range(colors):
            if (mine := near == k).any():
                centre[k] = np.average(space[mine], axis=0, weights=weight[mine])
    palette = np.zeros((colors, 4), np.uint8)
    for k in range(colors):
        if (mine := near == k).any():
            palette[k] = np.rint(np.average(points[mine], axis=0, weights=weight[mine]))
    error = float(np.sqrt(np.average(((palette[near].astype(float) - points) ** 2).mean(1), weights=weight)))
    return near[inverse].reshape(rgba.shape[:2]), palette, error


def swizzle(rows: np.ndarray) -> bytes:
    """Rows of bytes to blocks of 16 bytes by 8 rows."""
    height, width = rows.shape
    return rows.reshape(height // 8, 8, width // 16, 16).swapaxes(1, 2).tobytes()


def encode_image(image: Image.Image, cutout: bool = False, bits: int | None = None) -> tuple[bytes, dict]:
    rgba = np.asarray(image.convert("RGBA")).copy()
    height, width = rgba.shape[:2]
    if width not in (32, 64, 128, 256, 512) or height not in (8, 16, 32, 64, 128, 256, 512):
        raise ValueError(f"{width}x{height}: sides must be powers of two, 32 to 512 across")
    if cutout:
        rgba[..., 3] = np.where(rgba[..., 3] >= 128, 255, 0)
        rgba = clear_color(rgba)
    own = len(np.unique(rgba.reshape(-1, 4), axis=0))
    bits = bits or (4 if own <= 16 else 8)
    indices, palette, error = quantise(rgba, 1 << bits)
    indices = indices.astype(np.uint8)
    rows = indices[:, 0::2] | indices[:, 1::2] << 4 if bits == 4 else indices
    pixels, colours = swizzle(rows), palette.astype(np.uint8).tobytes()
    size = 48 + len(pixels) + len(colours)
    out = struct.pack("<4I", size, 0, 1, 1) + struct.pack("<3I2H", 16 + len(pixels), 1, 4 if bits == 4 else 5, width, height) + pixels
    out += struct.pack("<4I", 16 + len(colours), 2, 3, len(palette)) + colours
    return out, {"size": f"{width}x{height}", "bits": bits, "colours": own, "error": round(error, 2), "bytes": size}


def write_tmh(images: list[bytes]) -> bytes:
    return struct.pack("<8s2I", b".TMH0.14", len(images), 0) + b"".join(images)
