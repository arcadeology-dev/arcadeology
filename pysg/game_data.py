"""Where the per-game and per-family data live (three levels, see CLAUDE.md "Profili a tre livelli").

- families/hardware_profiles.json  machine families (CPS-2, Neo Geo...): decoders, capture, audio defaults.
                                   Distributed with the app.
- games/<set>/                     game profiles contributed by the community. Distributed with the app.
- local/<set>/                     the user's own game profiles and data. Never distributed; it wins over games/.

A game folder holds: profile.json (app profile), cheats.lua, sound.ps1 or sound.json (sound test configuration),
tracks.txt (sound test track list), sound_patch.txt and any other data file of that game. A file is read from
local/<set>/ when present there, else from games/<set>/. The app updates an existing file where it is found and
creates new files (generated audio configuration) in local/<set>/.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import paths

ROOT = paths.APP_DIR                # families/ and games/ (distributed with the app)
DATA_ROOT = paths.DATA_DIR          # local/ (the user's data; the project folder when running from the sources)
FAMILIES_DIR = ROOT / "families"
HARDWARE_PROFILES_FILE = FAMILIES_DIR / "hardware_profiles.json"
COMMUNITY_DIR = ROOT / "games"
LOCAL_DIR = DATA_ROOT / "local"
PROFILE_DRAFTS_FILE = LOCAL_DIR / "profile_drafts.json"

PROFILE_FILE = "profile.json"
CHEATS_FILE = "cheats.lua"          # hand-written Lua: only in local/ (code is never accepted from the community)
CHEATS_DATA_FILE = "cheats.txt"     # declarative cheats (mame_probe/sg_cheats.lua): the shareable format
NOTES_FILE = "notes.md"
TRACKS_FILE = "tracks.txt"
PLAYER_FILE = "player.json"         # the player's RAM addresses, found by `pysg find-player --save`
SOUND_PS1_FILE = "sound.ps1"
SOUND_JSON_FILE = "sound.json"


def game_layers(root: Path | None = None) -> list[Path]:
    """Game folders' parents, lowest priority first: community (program folder), then local (data folder).
    With root, both under that folder (tests, tools)."""
    if root is not None:
        return [Path(root) / COMMUNITY_DIR.name, Path(root) / LOCAL_DIR.name]
    return [ROOT / COMMUNITY_DIR.name, DATA_ROOT / LOCAL_DIR.name]


def find_game_file(setname: str, name: str, root: Path | None = None) -> Path | None:
    """local/<set>/<name> if present, else games/<set>/<name>, else None."""
    for layer in reversed(game_layers(root)):
        path = layer / setname / name
        if path.is_file():
            return path
    return None


def game_file(setname: str, name: str, root: Path | None = None) -> Path:
    """Path to read or write a game file: the existing one (local first), else the new one in local/<set>/."""
    found = find_game_file(setname, name, root)
    return found if found is not None else game_layers(root)[-1] / setname / name


def local_game_dir(setname: str, root: Path | None = None) -> Path:
    return game_layers(root)[-1] / setname


def load_player(setname: str, root: Path | None = None) -> dict:
    """The player's addresses of a game (player.json: x, y, ...), {} if not found yet."""
    path = find_game_file(setname, PLAYER_FILE, root)
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_player(setname: str, values: dict, root: Path | None = None, player: int = 1) -> Path:
    """Write the player's addresses to local/<set>/player.json (keys already there and not in `values` kept);
    player 2 under "p2"."""
    path = local_game_dir(setname, root) / PLAYER_FILE
    current = {}
    if path.is_file():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
    if player == 2:
        values = {"p2": {**(current.get("p2") or {}), **values}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**current, **values}, indent=2) + "\n", encoding="utf-8")
    return path


def with_player(profile: dict | None, setname: str, root: Path | None = None) -> dict | None:
    """The profile with its `player` addresses completed by player.json (the file's values win: newer)."""
    if profile is None:
        return None
    found = load_player(setname, root)
    if not found:
        return profile
    current = profile.get("player") or {}
    merged = {**current, **found}
    if isinstance(current.get("p2"), dict) or isinstance(found.get("p2"), dict):
        merged["p2"] = {**(current.get("p2") or {}), **(found.get("p2") or {})}
    return {**profile, "player": merged}


def load_game_profiles(root: Path | None = None) -> dict[str, dict]:
    """App profiles of every game folder (profile.json); a local profile replaces the community one of the same set.
    Ordered by title."""
    profiles: dict[str, dict] = {}
    for layer in game_layers(root):
        if not layer.is_dir():
            continue
        for path in sorted(layer.glob(f"*/{PROFILE_FILE}")):
            if path.parent.name.startswith("_"):
                continue                    # games/_template: the example for contributors, not a game
            record = json.loads(path.read_text(encoding="utf-8"))
            setname = record.get("setname") or path.parent.name
            if setname != path.parent.name:
                raise ValueError(f"{path}: setname {setname!r} diverso dal nome della cartella")
            record["setname"] = setname
            profiles[setname] = record
    return dict(sorted(profiles.items(), key=lambda item: str(item[1].get("title", item[0])).lower()))
