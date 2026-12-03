"""Automatic sound-test configuration for CPS-2 (QSound) games.

Verified on 19xx and Giga Wing (MAME 0.282, see CLAUDE.md "Audio — CPS-2"): the games send sound commands through
the shared RAM the audio CPU sees at 0xC000 (the 68000 at 0x618000, one byte per word): 16-bit code at C000/C001,
parameters at C002-C00C, trigger 0 at C00F (the audio CPU answers 0xFF). The sound test waits for the game's first
command (so the parameters hold the game's values), stops the 68000 cleanly on a "bra *" of its decrypted code and
then writes only code + trigger. The codes and the stop come from BridgeM1 (m1.xml and lists/en/<set>.lst): no
game-specific address is needed.

Writes sound.json and tracks.txt into the game folder (local/<set>/, see game_data.py), read by soundtest.ps1. A
hand-written sound.ps1 always wins and is never touched.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from .i18n import tr
from .game_data import SOUND_JSON_FILE, SOUND_PS1_FILE, TRACKS_FILE
from .m1list import convert

FAMILY_DEFAULTS = {
    "protocol": "qsound",
    "qs_cmd": "0xC000",        # audio CPU address of the command area (code high, low ... trigger at +0x0F)
    "qs_wait": "0x61801E",     # 68000 address of the trigger: wait for the game's first sound command
    "qs_wait_max": "3600",     # ...but not longer than this (frames)
    "boot": "900",
    "gap": "60",
    "stop": "0xFF00",
    "halt": ":maincpu:scan",   # SR 0x2700 + PC on the first "bra *" of the decrypted 68000 code
}
MUSIC_MAX_SECONDS = 330
SFX_MAX_SECONDS = 8


class AudioSetupError(ValueError):
    """The information needed to configure the sound test is missing."""


def m1_stop(m1_xml: Path, setnames: list[str]) -> tuple[str, int] | None:
    """(setname, stop code) from BridgeM1 m1.xml for the first set listed there."""
    if not m1_xml.is_file():
        return None
    root = ET.parse(m1_xml).getroot()
    games = {game.get("name"): game for game in root.iter("game")}
    for setname in setnames:
        game = games.get(setname)
        if game is not None:
            data = game.find("m1data")
            stop = data.get("stop") if data is not None else None
            return setname, int(stop) if stop is not None else 0xFF00
    return None


def find_track_list(m1_root: Path, setnames: list[str]) -> Path | None:
    lists = m1_root / "lists" / "en"
    return next((lists / f"{name}.lst" for name in setnames if (lists / f"{name}.lst").is_file()), None)


def setup_cps2_audio(setname: str, m1_root: Path, game_dir: Path, parent: str | None = None) -> dict:
    """Write <game_dir>/sound.json and <game_dir>/tracks.txt (game_dir = local/<set>); return a summary.
    Raises AudioSetupError."""
    setnames = [setname] + ([parent] if parent and parent != setname else [])
    if (game_dir / SOUND_PS1_FILE).is_file():
        return {"status": "manual", "config": str(game_dir / SOUND_PS1_FILE)}
    track_list = find_track_list(m1_root, setnames)
    if track_list is None:
        raise AudioSetupError(
            tr("no M1 track list for {sets} in {folder} (set the BridgeM1 folder)").format(
                sets=', '.join(setnames), folder=m1_root / 'lists' / 'en')
        )
    stop = m1_stop(m1_root / "m1.xml", setnames)
    config = {
        **FAMILY_DEFAULTS,
        **({"stop": f"0x{stop[1]:04X}"} if stop else {}),
        "source": {"tracks": str(track_list), "stop": f"m1.xml {stop[0]}" if stop else "family default 0xFF00"},
    }
    game_dir.mkdir(parents=True, exist_ok=True)
    (game_dir / SOUND_JSON_FILE).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    tracks = convert(str(track_list), str(game_dir / TRACKS_FILE), MUSIC_MAX_SECONDS, SFX_MAX_SECONDS)
    return {"status": "generated", "config": config, "tracks": len(tracks)}


def audio_config_exists(game_dir: Path) -> bool:
    """A game folder has a sound test configuration: hand-written sound.ps1, or sound.json + tracks.txt."""
    return (game_dir / SOUND_PS1_FILE).is_file() or (
        (game_dir / SOUND_JSON_FILE).is_file() and (game_dir / TRACKS_FILE).is_file()
    )
