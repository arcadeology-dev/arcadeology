"""Automatic sound-test configuration for CPS-1 games (family audio_auto "cps1_latch").

Verified on Final Fight (MAME 0.282): the 68000 writes the sound code to the low byte of the sound latch 0x800180
(read by the Z80 at 0xF008) and "no command" (0xFF) the frame after. The codes are those of the BridgeM1 lists
(decimal). The stop of m1.xml (Final Fight 0xF7) ends the music only: looping effects (the telephone) keep playing.
The game silences everything with its first command at power on (Final Fight 0xF0), so the sound test learns that
command during the boot (SG_LEARN_STOP) and sends it after the M1 stop. Codes 0xF0-0xFF are driver commands; every
other code not in the M1 list is scanned as a sound effect (8 s): `pysg audio` drops the silent ones and
`pysg sfx-groups` groups the rest.

CPS-1 QSound games (Cadillacs and Dinosaurs, The Punisher, Warriors of Fate, Slam Masters) talk to the audio CPU like
CPS-2, through the shared RAM the 68000 sees at 0xF18000: they get the CPS-2 configuration with that address
(verified on Cadillacs and Dinosaurs: first game command by frame 40, music in stereo, stop 0xFF00 between tracks).

Writes sound.json and tracks.txt into the game folder (local/<set>/); a hand-written sound.ps1 always wins.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from . import cps2_audio
from .cps2_audio import AudioSetupError, find_track_list
from .game_data import SOUND_JSON_FILE, SOUND_PS1_FILE, TRACKS_FILE
from .i18n import tr
from .m1list import convert

FAMILY_DEFAULTS = {
    "cmd": "0x800181",          # sound latch, low byte of the word at 0x800180
    "idle": "0xFF",             # "no command", written the frame after each code (as the games do)
    "stop": "0xF7",             # most CPS-1 drivers; replaced by the stop of m1.xml when listed
    "learn_stop": "1",          # + the game's first command (silences the effects too)
    "boot": "300",
    "gap": "60",
    "halt": ":maincpu:scan",    # 68000 parked on its first "bra *", SR 0x2700
}
QSOUND_DEFAULTS = {**cps2_audio.FAMILY_DEFAULTS, "qs_wait": "0xF1801E"}
QSOUND_BOARD = "QSound"
MUSIC_MAX_SECONDS = 330
SFX_MAX_SECONDS = 8
SCAN_CODES = range(1, 0xF0)     # 0xF0-0xFF: driver commands (stop, fade...)


def m1_game(m1_xml: Path, setnames: list[str]) -> tuple[str, str, int | None] | None:
    """(setname, board, stop code) from BridgeM1 m1.xml for the first set listed there."""
    if not m1_xml.is_file():
        return None
    games = {game.get("name"): game for game in ET.parse(m1_xml).getroot().iter("game")}
    for setname in setnames:
        game = games.get(setname)
        if game is not None:
            data = game.find("m1data")
            stop = data.get("stop") if data is not None else None
            return setname, game.get("board") or "", int(stop) if stop is not None and int(stop) >= 0 else None
    return None


def setup_cps1_audio(setname: str, m1_root: Path, game_dir: Path, parent: str | None = None,
                     scan: bool = True) -> dict:
    """Write <game_dir>/sound.json and tracks.txt (BridgeM1 tracks + scan of the other codes as effects)."""
    setnames = [setname] + ([parent] if parent and parent != setname else [])
    if (game_dir / SOUND_PS1_FILE).is_file():
        return {"status": "manual", "config": str(game_dir / SOUND_PS1_FILE)}
    track_list = find_track_list(m1_root, setnames)
    if track_list is None:
        raise AudioSetupError(
            tr("no M1 track list for {sets} in {folder} (set the BridgeM1 folder)").format(
                sets=', '.join(setnames), folder=m1_root / 'lists' / 'en'))
    game = m1_game(m1_root / "m1.xml", setnames)
    qsound = game is not None and QSOUND_BOARD in game[1]
    game_dir.mkdir(parents=True, exist_ok=True)
    tracks_path = game_dir / TRACKS_FILE
    listed = convert(str(track_list), str(tracks_path), MUSIC_MAX_SECONDS, SFX_MAX_SECONDS)
    if qsound:
        config = {**QSOUND_DEFAULTS, **({"stop": f"0x{game[2]:04X}"} if game[2] is not None else {})}
        scanned = []
    else:
        config = {**FAMILY_DEFAULTS, **({"stop": f"0x{game[2]:02X}"} if game and game[2] is not None else {})}
        listed_codes = {int(line.split("|", 1)[0]) for line in listed}
        scanned = [code for code in SCAN_CODES if code not in listed_codes] if scan else []
        lines = listed + [f"{code}|sfx_{code:03d}.wav|{SFX_MAX_SECONDS}" for code in scanned]
        tracks_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    config["source"] = {"tracks": str(track_list), "m1": f"m1.xml {game[0]} ({game[1]})" if game else "not listed",
                        "scanned_codes": len(scanned)}
    (game_dir / SOUND_JSON_FILE).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return {"status": "generated", "config": config, "tracks": len(listed), "scanned": len(scanned),
            "qsound": qsound}
