# Community game profiles

This folder holds the profiles of single games, one folder each: `games/<setname>/`.
The engine already knows the **machine families** (CPS-1, CPS-2, Neo Geo, Mega Drive: `families/hardware_profiles.json`): graphics
decoder, capture, automatic audio, automatic tour templates. A game profile only adds what belongs to that game:
usually the level address, the cheats and the level names.

Your personal profiles live in `local/<setname>/` (never distributed) and take precedence over the ones in this
folder.

## What a folder may contain

| File | Required | Content |
|---|---|---|
| `profile.json` | yes | the game profile (see below) |
| `cheats.txt` | with `auto_cheats` or `auto_tour` | deterministic cheats, data only |
| `sound.json` + `tracks.txt` | no | audio, only if it differs from the family's automatic setup |
| `notes.md` | recommended | what was verified, how, with which MAME version, sources |

**No code**: `.lua`, `.ps1`, `.py`, `.cmd` files, executables and the like are refused, because they would run on
the computer of everyone who installs the profile. Cheats go in `cheats.txt`; if a game needs something the format
cannot express, propose an extension of the format instead of a script.

## How to create a profile

1. Copy `_template/` to a folder named after the MAME set (e.g. `games/shocktro/`) and put the same name in
   `setname`.
2. **Starting profile**: in the app, "Create draft profile" and "Analyse hardware" recognise the family; this alone
   is enough to capture the demo and extract sprites and audio.
3. **Level address** (sheets split by level, automatic tour): look for it in the MAME cheat collection
   (`<set>.xml`, cheats such as "Select Starting Level / Stage / Mission") or with the debugger. It is the byte
   holding "level - 1".
4. **Game in progress or demo**: already known for the Neo Geo (BIOS). For the other families
   `python -m pysg find-game-flag <set>` looks for the byte that tells the demo from a game.
5. **Cheats** (`cheats.txt`): infinite lives and invincibility are enough for the automatic tour. Directives:
   - `start N`: first frame to apply them (default 600)
   - `cpu :tag`: CPU of the following lines (default `:maincpu`)
   - `write ADDR VALUE`: every frame byte ADDR = VALUE (a 68000 word = two lines, high byte at the lower address)
   - `setbits ADDR MASK`: every frame sets the MASK bits of byte ADDR
   - `level ADDR`: starting level chosen in the app (written as level - 1, only while the byte holds 0)
   - `choice ADDR [VALUE]`: the player's choice (plane, weapon, character): the chosen index, or VALUE
6. **Automatic tour** (`auto_tour`): `level_addr`, `last_level` and, if needed, a template other than the family
   default (`"template": "shmup"`) or single inputs in `env`. Try the tour from the app.
7. **Check**: `python -m pysg check-game games/<set>`. It must say "valid and shareable profile".

## profile.json

| Key | Meaning |
|---|---|
| `setname`, `title` | MAME set name (= folder name) and title |
| `graphics` | family: `cps1`, `cps2`, `neogeo` or `megadrive` |
| `audio` | `true` enables "Extract audio" (the family's automatic setup is almost always enough) |
| `level_addr` | address of the "level - 1" byte (when there is no automatic tour) |
| `auto_cheats` | `levels` (number of levels), `planes` (names of the choices), `choice_label`: "Weapon", "Character" or "Plane" (translated by the app; other texts are shown as written) |
| `auto_tour` | `level_addr`, `last_level`, `default_choice`, `template`, `env` (`SG_TOUR_*` keys only) |
| `graphics_options` | `level_read: "level"` (sheets per level), `level_names` (e.g. `{"8": "tutorial"}`), `object_grouping` (how sprites form a character: CPS-1 `grid` or `contact`, CPS-2 `auto`, `blocks` or `contact`, Mega Drive `vram_block`, `contact` or `owner`), `linked_colors` (CPS-1 and CPS-2, with `contact`: colour groups of the same characters, e.g. `[[30, 31]]`) |
| `controls_note` | optional note shown before recording a game (what the buttons do) |

Everything else (capture sampling, scale, validation, automatic audio) comes from the family: write it only when the
game needs a different value.

## What not to include

- Anything that comes from the ROMs: pictures, sounds, extracted data, capture sessions.
- Track names copied from third-party lists (e.g. BridgeM1): the app reads them from the user's own copy.
- Addresses or values you are not sure about, without saying so in `notes.md`.

Always cite your sources in `notes.md` (e.g. "cheats from mslug.xml, MAME cheat collection 0.264, Pugsy").
Write shared files in English (notes, comments, names of the choices). Game titles are trademarks of their owners:
a folder holds only data (addresses and settings), never ROMs, graphics or sounds from the game.
