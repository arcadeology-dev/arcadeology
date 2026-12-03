"""Automatic sound-test configuration for Neo Geo (MVS) games (family audio_auto "neogeo_latch").

Verified on Metal Slug (MAME 0.282, see CLAUDE.md "Audio — Neo Geo"): the 68000 writes the sound code to REG_SOUND
0x320000 (high byte) and the Z80 gets an NMI. The sound test parks the 68000 on a "bra *" with interrupts masked,
kicks the watchdog (0x300001) every frame and stops each track with code 0x03 (reset of the sound driver: silent
within 0.25 s). Codes 0x00-0x03 are driver commands on every Neo Geo game (0x00/0x30 bank switches in some lists do
not stop the music). The music names come from BridgeM1 (lists/en/<set>.lst); every other code from 4 to 255 is
scanned as a sound effect (8 s): `pysg audio` drops the silent ones and `pysg sfx-groups` groups the rest.

Writes sound.json and tracks.txt into the game folder (local/<set>/); a hand-written sound.ps1 always wins.
"""
from __future__ import annotations

import json
from pathlib import Path

from .cps2_audio import AudioSetupError, find_track_list
from .i18n import tr
from .game_data import SOUND_JSON_FILE, SOUND_PS1_FILE, TRACKS_FILE
from .m1list import convert

FAMILY_DEFAULTS = {
    "cmd": "0x320000",          # REG_SOUND, high byte
    "boot": "1800",             # BIOS boot done, the cartridge Z80 program (M1 ROM) is running
    "gap": "60",
    "stop": "0x03",             # reset of the sound driver
    "halt": ":maincpu:scan",    # 68000 parked on its first "bra *", SR 0x2700
    "kick": "0x300001",         # watchdog
}
MUSIC_MAX_SECONDS = 330
SFX_MAX_SECONDS = 8
DRIVER_COMMANDS = range(0, 4)   # never scanned: 0/1 bank or slot switch, 2 eyecatch (listed by M1 when it plays), 3 reset
SCAN_CODES = range(4, 256)


def setup_neogeo_audio(setname: str, m1_root: Path, game_dir: Path, parent: str | None = None,
                       scan: bool = True) -> dict:
    """Write <game_dir>/sound.json and tracks.txt (BridgeM1 music + scan of the other codes as effects)."""
    setnames = [setname] + ([parent] if parent and parent != setname else [])
    if (game_dir / SOUND_PS1_FILE).is_file():
        return {"status": "manual", "config": str(game_dir / SOUND_PS1_FILE)}
    track_list = find_track_list(m1_root, setnames)
    if track_list is None:
        raise AudioSetupError(
            tr("no M1 track list for {sets} in {folder} (set the BridgeM1 folder)").format(
                sets=', '.join(setnames), folder=m1_root / 'lists' / 'en')
        )
    game_dir.mkdir(parents=True, exist_ok=True)
    tracks_path = game_dir / TRACKS_FILE
    listed = convert(str(track_list), str(tracks_path), MUSIC_MAX_SECONDS, SFX_MAX_SECONDS)
    listed_codes = {int(line.split("|", 1)[0]) for line in listed}
    scanned = [code for code in SCAN_CODES if code not in listed_codes] if scan else []
    lines = listed + [f"{code}|sfx_{code:03d}.wav|{SFX_MAX_SECONDS}" for code in scanned]
    tracks_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    config = {**FAMILY_DEFAULTS, "source": {"tracks": str(track_list), "scanned_codes": len(scanned)}}
    (game_dir / SOUND_JSON_FILE).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return {"status": "generated", "config": config, "tracks": len(listed), "scanned": len(scanned)}
