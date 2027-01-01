# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes ranch-pens.txt, which goes beside ranch.pac: which animals live in which pen, and the room they have.

    python3 tools/ranch/make_pens.py layout.json enclos-contours.json ranch-pens.txt

layout.json is the ranch's plan; enclos-contours.json comes from assets/ranch/blend/enclosures.py, whose "_animals" part
holds, for each pen, the inner face of its fence, its gate and the solid things inside. The game program reads the result
(games/mhfu/host/ranch_animals_place.hpp): run this again when a pen moves, no code changes.
"""
from __future__ import annotations

import json
import sys

ANIMALS = {"round": ("kelbi", 4), "hex": ("mosswine", 2), "terraces": ("anteka", 2), "pond": ("hermitaur", 1), "aviary": ("hornetaur", 1), "long": ("popo", 1)}
WATER = {"pond": -25}
# The aviary's own room for flying, from its model: under the perches or over them, and where nothing is in between
# (from the middle of the pen).
AIR = {"aviary": (6, 345, (43, 159))}
# Solids an animal eats beside. In the Mosswine's pen the wallow is its middle.
FOOD = ("feeder", "log", "logs", "stable")
WALLOWS = ("hex",)


def line(what: str, *values: float) -> str:
    return " ".join([what] + [f"{v:.1f}".rstrip("0").rstrip(".") for v in values])


def pens(layout: dict, contours: dict) -> str:
    out = ["# The ranch's pens, made by tools/ranch/make_pens.py: x and z in the game's units."]
    for pen in layout["enclosures"]:
        name = pen["id"]
        room, (animal, count) = contours["_animals"][name], ANIMALS[name]
        x, _, z = pen["center"]
        out += ["", f"pen {name}", f"animals {animal} {count}", line("inside", *(v for p in room["inner"] for v in p))]
        if name in AIR:
            low, high, (dx, dz) = AIR[name]
            out += [line("air", low, high), line("climb", x + dx, z + dz)]
        else:
            out.append(line("gate", *room["gate"]["middle"]))
        for solid in room["obstacles"]:
            if "outline" not in solid:
                continue  # a remark for people
            points = solid["outline"]
            out.append(line("solid", *(v for p in points for v in p)))
            if solid["name"].split("_")[-1] in FOOD:
                out.append(line("food", *(sum(p[k] for p in points) / len(points) for k in (0, 1))))
        if name in WALLOWS:
            out.append(line("wallow", x, z))
        if name in WATER:
            out.append(line("water", WATER[name]))
    return "\n".join(out) + "\n"


def main() -> None:
    layout, contours, out = sys.argv[1:4]
    with open(layout, encoding="utf-8") as a, open(contours, encoding="utf-8") as b:
        text = pens(json.load(a), json.load(b))
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"{out}: {sum(count for _, count in ANIMALS.values())} animals, {len(text)} bytes")


if __name__ == "__main__":
    main()
