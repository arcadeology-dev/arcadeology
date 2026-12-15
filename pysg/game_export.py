"""Shareable copy of one of the user's game folders (local/<set>/ -> share/<set>/): `pysg export-game`.

Kept: profile.json reduced to the game's own fields (values equal to the family's app_profile or tour template are
dropped: the family supplies them), cheats.txt, notes.md, and sound.json / tracks.txt when the family cannot
rebuild them (no automatic audio setup: Mega Drive drivers are studied game by game and have no M1 lists). Left
out: code (cheats.lua, sound.ps1: not accepted from the community), sound.json / tracks.txt of the families with
an automatic audio setup (track names copied from BridgeM1 lists; the setup rebuilds the configuration from the
user's own BridgeM1 copy, effect scan and grouping included) and any other file (study data, backups). The copy is
then checked as a community profile.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import game_data
from .i18n import tr

SHARE_DIR = game_data.DATA_ROOT / "share"
EXPORTED_FILES = (game_data.CHEATS_DATA_FILE, game_data.NOTES_FILE)


def _without_defaults(value: dict, defaults: dict) -> dict:
    """`value` minus the entries equal to `defaults` (recursively); emptied sub-dicts are dropped."""
    result = {}
    for key, item in value.items():
        default = defaults.get(key)
        if isinstance(item, dict) and isinstance(default, dict):
            reduced = _without_defaults(item, default)
            if reduced:
                result[key] = reduced
        elif key not in defaults or item != default:
            result[key] = item
    return result


def keeps_audio_files(profile: dict, hardware_profiles: list[dict]) -> bool:
    """True if the shared copy must carry sound.json / tracks.txt: the game has audio and its family has no
    automatic audio setup (`audio_auto`) that would rebuild them."""
    from .app import family_of

    if not profile.get("audio"):
        return False
    hardware = family_of(profile, hardware_profiles)
    return not ((hardware or {}).get("app_profile") or {}).get("audio_auto")


def minimal_profile(profile: dict, hardware_profiles: list[dict]) -> dict:
    """The game's own fields: whatever the family already gives (app_profile, tour template env) is removed."""
    from .app import family_of

    hardware = family_of(profile, hardware_profiles)
    if hardware is None:
        return dict(profile)
    defaults = json.loads(json.dumps(hardware.get("app_profile") or {}))
    tour = profile.get("auto_tour")
    if isinstance(tour, dict):
        template_name = tour.get("template") or (defaults.get("auto_tour") or {}).get("template")
        template = (hardware.get("tour_templates") or {}).get(template_name) or {}
        defaults.setdefault("auto_tour", {})["env"] = dict(template.get("env") or {})
    reduced = _without_defaults(profile, defaults)
    for key in ("setname", "title", "graphics"):          # always explicit in a shared profile
        if key in profile:
            reduced[key] = profile[key]
    ordered = {key: reduced.pop(key) for key in ("setname", "title", "graphics") if key in reduced}
    return {**ordered, **reduced}


def export_game(setname: str, destination: Path | None = None, hardware_profiles: list[dict] | None = None) -> dict:
    """Write the shareable copy of local/<set>/ and return {"folder", "files", "left_out", "findings"}."""
    from .game_check import check_game_folder
    from .hardware_profiles import load_hardware_profiles

    source = game_data.local_game_dir(setname)
    if not (source / game_data.PROFILE_FILE).is_file():
        raise ValueError(tr("{setname}: no profile in {folder}").format(setname=setname, folder=source))
    if hardware_profiles is None:
        hardware_profiles = load_hardware_profiles(game_data.HARDWARE_PROFILES_FILE)
    target = Path(destination) if destination is not None else SHARE_DIR / setname
    if target.exists():
        shutil.rmtree(target)                              # a previous export of the same game: rebuilt
    target.mkdir(parents=True)
    profile = json.loads((source / game_data.PROFILE_FILE).read_text(encoding="utf-8"))
    (target / game_data.PROFILE_FILE).write_text(
        json.dumps(minimal_profile(profile, hardware_profiles), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files = [game_data.PROFILE_FILE]
    exported = EXPORTED_FILES
    if keeps_audio_files(profile, hardware_profiles):
        exported += (game_data.SOUND_JSON_FILE, game_data.TRACKS_FILE)
    for name in exported:
        if (source / name).is_file():
            shutil.copy2(source / name, target / name)
            files.append(name)
    left_out = sorted(path.relative_to(source).as_posix() for path in source.rglob("*")
                      if path.is_file() and path.relative_to(source).as_posix() not in files)
    findings = check_game_folder(target, community=True, hardware_profiles=hardware_profiles)
    return {"folder": target, "files": files, "left_out": left_out, "findings": findings}
