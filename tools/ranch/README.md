# Ranch tools: from our models to a stage pack

Turns glTF models, PNG pictures and collision nodes made for MHForever into a complete Freedom Unite stage pack. Every
byte is written by this code; nothing of the game is read. Python 3 with numpy and Pillow. GPL-3.0-or-later.

```
python3 build_pack.py --models terrain.glb enclosures.glb --textures textures/ --layout layout.json --out ranch.pac --report
python3 walk.py --models terrain.glb enclosures.glb --layout layout.json --picture map.png
python3 make_pens.py layout.json enclos-contours.json ranch-pens.txt   # the animals' room; the second from assets/ranch/blend/enclosures.py
python3 test_scene.py scene/                      # a small scene to try the converter with
python3 check_pack.py ranch.pac --models ... --textures ... --blacksmith <checkout> --formats <mhfu_model's folder>
```

`check_pack.py` needs a pack built with `--no-split` (the cut triangles are not the models') and the two outside readers.

| File | What it does |
|---|---|
| `build_pack.py` | roles of the nodes, budget, the package |
| `glb.py` | reads and writes .glb |
| `pmo.py` | PMO 1.0 models: meshes, materials, GE display lists, strips |
| `tmh.py` | TMH 0.14 textures: 4 and 8 bits, swizzled |
| `hits.py` | HITS collision: grid, lists, triangles and their flags |
| `environment.py` | entry 3 (light, fog) and entry 4 (camera zones) |
| `view.py` | the town camera, and the triangles the GE drops beside it, which are cut |
| `make_pens.py` | `ranch-pens.txt`, beside the pack: which animals live where |
| `walk.py` | where a hunter can go, and where the camera cannot see him |

Seen in the game (EU, stage 216 replaced): the stage is drawn without culling (every triangle from both sides), nothing
under an alpha of 0x80 is drawn, a hunter stops 48 units from a wall, and in town mode only a camera zone of kind 3 follows him.

Formats: mhfu-blacksmith by vallode (https://github.com/vallode/mhfu-blacksmith, GPL-3.0-or-later), mhff by svanheulen
(https://github.com/svanheulen/mhff, GPL-3.0) and the notes of mhfu_model (GPL-3.0). No code of theirs was copied; the camera zones of
entry 4 and the overlay's lists were read in the game's code for this.
