# 21. Mods

A mod changes Freedom Unite's data: texts, models, textures, sounds, quests, tables of values. It is a `.zip` the player
adds in **Game settings → Mods**, and can switch off, reorder or remove there. The player's disc image is never written: the
changes are made to what the game reads, each time it starts.

A mod cannot change the game's **code**: MHForever runs a recompiled copy of it. A mod that tries is refused, with the reason
shown under it in the launcher.

## 1. The .zip

```
my-mod.zip
  mod.json
  files/
    5410.bin            replaces file 5410 of the game
    4021-sword.bin      the number counts; a name after - _ or . is for you
```

A single folder around all this is fine. Everything else in the archive is ignored (a readme, sources).

`mod.json`:

```json
{
  "format": 1,
  "id": "cheap-potions",
  "name": "Cheap potions",
  "version": "1.0",
  "author": "You",
  "description": "Potions cost 1z.",
  "games": ["ULES01213"],
  "patches": [
    { "address": "0x0899D24C", "from": "42 00 00 00", "to": "01 00 00 00" }
  ]
}
```

| Field | |
|---|---|
| `format` | Always 1 |
| `id` | `a-z`, `0-9`, `-`, `_`, `.`; adding a mod with the same id updates the one there |
| `name`, `version`, `author`, `description` | Shown in the launcher; optional |
| `games` | The releases it is for: `ULES01213` (Europe), `ULUS10391` (North America), `ULJM05500` (Japan), `ULJM05500-FUC` (FUComplete). File numbers and addresses differ between releases, so most mods need one .zip for each |
| `patches` | Optional: bytes to change in place, see below |

### Whole files

The game's data is one archive, `DATA.BIN`, whose files have numbers and no names. A file in `files/` replaces the one with its
number, unscrambled: MHForever scrambles it as the disc does. It **cannot be larger than the original**; a smaller one is filled
with zeros.

### Patches

Better for a few values: they hold hardly any of the game's data, and two mods can patch the same file. Bytes are hexadecimal, and
numbers are decimal or `"0x..."`.

- `{ "file": 19, "offset": "0x380E", "from": "...", "to": "..." }`: in a file of `DATA.BIN`. For a code overlay
  (`games/mhfu/regions/<disc>/overlays.toml`) only its data can change, after its code.
- `{ "address": "0x0899D24C", "from": "...", "to": "..." }`: in the executable's data, at its address in the game's memory
  (those in `regions/<disc>/symbols.toml`, `[data]`).

`from` is what must be there before, as long as `to`. If it is not, the mod is not applied: it was made for another version, or
another mod changed the same bytes.

## 2. Getting the game's files

From your own copy, already added to MHForever:

```
MHForever-cli --extract-files <folder> --files 19,5340-5420
```

writes them unscrambled as `19.bin`, `5340.bin`... Without `--files`, all of them (about 750 MB for the European release).
Edit one, put it in `files/`, zip, add. `MHForever-cli --mod my-mod.zip` adds it from a script.

These files are Capcom's: do not share them. A shared mod should hold your own work, and use patches rather than whole files
wherever only some values change.

## 3. How mods apply

- In the launcher's order, from the top, each **wholly or not at all**. A later whole file replaces an earlier mod's changes to it;
  a later patch sees the files as the earlier mods left them.
- When the game starts. Changing the list while it runs does nothing until the next start.
- Online, the game trusts each player's own data: hunters with different monsters, quests or weapons will not see the same hunt.
- The game's own **Data Install** (title menu) copies its files to the memory stick and reads them from there, where mods do not
  reach. The launcher warns when the copy has one.
- HD textures have their own format and place: **Texture pack** (`07-launcher-ux.md`).

## 4. Implementation

- `core/mods/`: the .zip reader, `mod.json`, installing, conflicts. An archive is untrusted: sizes and offsets are checked, and only
  `mod.json` and numbered files are written, under names MHForever makes.
- `games/mhfu/host/mods.cpp`: applies them to `DATA.BIN` and the executable's data. `RuntimeOptions::disc_overlay` puts the changed
  bytes over each disc read.
- The game checks one load in twenty against a table of its files' SHA-1 in the executable, and reads a file that differs again. The
  entry of each changed file is updated; the table is found by looking for the original's hash, so it needs no address.
- The game program writes what each mod came to (`--mods-report`), which the launcher shows.
