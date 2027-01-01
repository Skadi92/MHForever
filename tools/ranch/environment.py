# SPDX-License-Identifier: GPL-3.0-or-later
"""Entries 3 (light and fog) and 4 (camera) of a stage pack, with our own values.

Entry 3, 170 bytes, read by EU 0x088CAEC8 (then 0x088CC128, 0x088CC190, 0x088CC24C); what the lights and the sun do is as
mhfu-blacksmith's docs/village.md found it:
  +0x00 u16  2: the whole block (1: without the sun)        +0x32 3 x vec3  the lights' colours
  +0x02 rgba fog colour                                     +0x56 3 x vec3  ambient, added together
  +0x06 f32  fog start, +0x0A f32 fog end                   +0x7A vec3      where the sun is: flare, characters' shadows
  +0x0E 3 x vec3  the way the characters' lights travel     +0x86 4 bytes   flare; +0x8A 8 x rgba, the flare's colours
The scenery has no light of its own: its shade is in its vertices.

Entry 4, read by EU 0x08814A14 (zones 0x08815024, 0x08815108, 0x08815260; camera 0x08812BD0, 0x08886E50):
  +0x00 u8 2, 1; +0x02 u16 zones, the default one counted; +0x04 u16 cells across, deep; +0x08 u16 their size x, z;
  +0x14 u32 x 2 the same; +0x1C u32 where the cells are: {u32 zones, u32 where their list is} each; +0x20 u32 the first
  list; +0x24 u32 the end of the lists; +0x30 the default zone, then the others.
  A zone is 0x300 bytes, then its areas (0x40 each):
  +0x00 u8 0x80, or 0 in the default one of a town; +0x01 number; +0x02 how its camera works: 0 the quest's, which turns
  with the player and DOES NOT MOVE AT ALL in town mode; 3 a fixed way of looking that follows the hunter; 1, 2 set places.
  +0x03 2; +0x04 1: the height looked at is at +0x3C, 2: at +0x48; +0x05 areas; +0x08 4 x f32, as the game's.
  +0x18 u32 where the areas are, from the zone. With 3: +0x20 vec3 from the hunter to the eye, +0x50 angle of view.
  With 0: +0x20 angle of view and, from +0x40, five tilts of 8 f32 {?, eye height, distance, 0, look height, 0, ?, 0}.
  An area: f32 x0, x3, z0, z3, x1, x2, z1, z2 (corners 0 1 3 2 around), vec3 a corner on the ground, u32 0, vec3 up, f32 height.
"""
from __future__ import annotations

import math
import struct

from view import REACH, Zone

FOG = (206, 216, 226)
FOG_RANGE = (1200.0, 24000.0)
LIGHTS = (((-0.7, -1.0, 0.6), (0.98, 0.95, 0.88)),  # the sun, high
          ((0.8, -0.6, -0.5), (0.42, 0.50, 0.62)),  # the sky, blue, from the other side
          ((0.0, 1.0, 0.0), (0.16, 0.17, 0.20)))  # what the snow throws back
AMBIENT = ((0.24, 0.25, 0.28), (0.12, 0.13, 0.15), (0.10, 0.10, 0.12))
SUN = (21000.0, 17000.0, -2000.0)
FLARE = ((255, 250, 235, 24),) * 4 + ((255, 255, 255, 0),) * 4

VIEW_DEGREES = 50.0
# (eye height, distance, look height): upwards, usual, low, from the ground, from above
TILTS = ((305.0, 165.0, 185.0), (270.0, 495.0, 170.0), (145.0, 490.0, 170.0), (62.0, 450.0, 208.0), (400.0, 220.0, 195.0))
GROUND, HEIGHT = -1000.0, 4000.0  # the zones, from the ground up


def light_and_fog() -> bytes:
    out = struct.pack("<H4B2f", 2, *FOG, 255, *FOG_RANGE)
    vectors = [way for way, _ in LIGHTS] + [colour for _, colour in LIGHTS] + list(AMBIENT) + [SUN]
    out += b"".join(struct.pack("<3f", *v) for v in vectors) + bytes((0, 0, 0xC0, 1))
    out += b"".join(bytes(colour) for colour in FLARE)
    assert len(out) == 170
    return out


def camera(zones: list[Zone]) -> bytes:
    shared = struct.pack("<4f", 100.0, 2500.0, 1.0, 0.75)
    default = (bytes((0x80, 0, 0, 0, 0, 0, 0, 0)) + shared).ljust(0x20, b"\0") + struct.pack("<f", math.radians(VIEW_DEGREES)).ljust(0x20, b"\0")
    for eye, distance, look in TILTS:
        default += struct.pack("<8f", 0.0, eye, distance, 0.0, look, 0.0, 80.0, 0.0)
    out, starts = default.ljust(0x300, b"\0"), []
    for number, zone in enumerate(zones, 1):
        starts.append(0x30 + len(out))
        body = bytearray((bytes((0x80, number, 3, 2, 1, len(zone.areas), 0, 0)) + shared).ljust(0x300, b"\0"))
        struct.pack_into("<I", body, 0x18, len(body))
        struct.pack_into("<3f", body, 0x20, *zone.eye)
        struct.pack_into("<f", body, 0x3C, zone.look)
        struct.pack_into("<f", body, 0x50, math.radians(zone.view))
        for x0, z0, x1, z1 in zone.areas:
            body += struct.pack("<8f3fI4f", x0, x1, z0, z1, x1, x0, z0, z1, x0, GROUND, z0, 0, 0.0, 1.0, 0.0, HEIGHT)
        out += bytes(body)
    cells_at = 0x30 + len(out)
    lists = struct.pack(f"<{2 + len(starts)}I", len(starts), cells_at + 8, *starts)
    head = struct.pack("<2B5H7I", 2, 1, 1 + len(starts), 1, 1, REACH, REACH, 0, 0, REACH, REACH, cells_at, cells_at + 8, cells_at + len(lists))
    return head.ljust(0x30, b"\0") + out + lists
