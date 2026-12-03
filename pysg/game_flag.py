"""Find a RAM byte that tells "attract mode" (title, demo) from "game in progress".

The probe (mame_probe/find_game_flag.lua) lets the game run its attract mode, then inserts a coin, presses Start and
plays, dumping the work RAM every few frames. A good flag takes values during the game that it never takes during
the attract mode - including the demo, which uses lives, score and level like a real game, so those bytes drop out.
Two runs with Start at different times must agree. Neo Geo check: BIOS_USER_MODE 0x10FDAF (1 attract, 2 game).
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

BOOT_FRAMES = 600            # power-on checks: RAM holds test patterns
SETTLE_FRAMES = 600          # after Start: selection screens, the game sets itself up
GAME_WINDOW = 2400           # game samples: the first 40 s of play after SETTLE_FRAMES
RETURN_WINDOW = 1800         # last 30 s of the probe: back in attract mode after the game over (idle player)
MAX_GAME_VALUES = 2


@dataclass(frozen=True)
class ProbeRun:
    frames: np.ndarray       # frame number of each dump
    ram: np.ndarray          # (dumps, ram size) uint8
    coin_at: int
    start_at: int
    idle: bool = False


def parse_range(text: str) -> tuple[int, int]:
    first, last = (int(part, 0) for part in text.split("-"))
    if last < first or (last - first + 1) % 4:
        raise ValueError(f"Intervallo RAM non valido (serve una lunghezza multipla di 4): {text}")
    return first, last


def load_run(folder: Path, ram_range: tuple[int, int], coin_at: int, start_at: int, idle: bool = False) -> ProbeRun:
    size = ram_range[1] - ram_range[0] + 1
    frames = np.array([int(line) for line in (folder / "frames.txt").read_text().split()], np.int64)
    ram = np.fromfile(folder / "ram.bin", np.uint8)
    if ram.size != frames.size * size:
        raise ValueError(f"{folder}: {ram.size} byte di RAM per {frames.size} dump da {size}")
    return ProbeRun(frames, ram.reshape(frames.size, size), coin_at, start_at, idle)


def run_candidates(run: ProbeRun) -> dict[int, tuple[frozenset, frozenset]]:
    """{offset: (attract values, game values)} for the bytes whose game values (at most MAX_GAME_VALUES) never
    occur during the attract mode of this run."""
    game_start = run.start_at + SETTLE_FRAMES
    before = (run.frames >= BOOT_FRAMES) & (run.frames < run.coin_at - 30)
    if run.idle:
        # the probe ends with the idle player's game over and the attract mode again: a real flag takes its attract
        # values back, while RAM the game used keeps stale values
        after = run.frames > run.frames.max() - RETURN_WINDOW
        attract = run.ram[before | after]
        game = run.ram[(run.frames >= game_start) & (run.frames < game_start + GAME_WINDOW)]
    else:
        # long active play (cheats, fire): score, enemies, positions keep changing, a flag stays put
        attract = run.ram[before]
        game = run.ram[run.frames >= game_start]
    if not len(attract) or not len(game):
        raise ValueError("Troppo pochi campioni di attract o di partita: allunga la sonda")
    sorted_game = np.sort(game, axis=0)
    distinct = 1 + (np.diff(sorted_game.astype(np.int16), axis=0) != 0).sum(axis=0)
    low, high = sorted_game[0], sorted_game[-1]
    ok = distinct <= MAX_GAME_VALUES
    ok &= ~((attract == low) | (attract == high)).any(axis=0)
    result = {}
    for offset in np.nonzero(ok)[0]:
        result[int(offset)] = (frozenset(np.unique(attract[:, offset]).tolist()),
                               frozenset(np.unique(game[:, offset]).tolist()))
    return result


def combine(runs: list[ProbeRun], base: int) -> list[dict]:
    """Candidates found in every run with the same game values, best first: one game value, few attract values."""
    per_run = [run_candidates(run) for run in runs]
    common = set(per_run[0])
    for candidates in per_run[1:]:
        common &= set(candidates)
    ranked = []
    for offset in common:
        game_values = per_run[0][offset][1]
        if any(candidates[offset][1] != game_values for candidates in per_run[1:]):
            continue
        attract_values = frozenset().union(*(candidates[offset][0] for candidates in per_run))
        ranked.append({
            "address": f"0x{base + offset:X}",
            "game_values": sorted(game_values),
            "attract_values": sorted(attract_values),
        })
    # bytes that are always 0 in attract mode last: RAM the demo never uses (mslug: 109 of 136 candidates); a state
    # flag holds a definite value in attract mode too (Neo Geo BIOS_USER_MODE 0x10FDAF: 0/1 attract, 2 game -> 5th)
    ranked.sort(key=lambda item: (item["attract_values"] == [0], len(item["game_values"]),
                                  len(item["attract_values"]), item["address"]))
    return ranked


def probe(mame: Path, rompath: str | None, setname: str, ram_range: tuple[int, int], inputs: dict,
          out_dir: Path, coin_at: int, play_frames: int, script: Path, log=print, idle: bool = False,
          extra_env: dict | None = None) -> ProbeRun:
    out_dir.mkdir(parents=True, exist_ok=True)
    start_at = coin_at + 120
    env = {
        "SG_OUT": str(out_dir).replace("\\", "/"),
        "SG_RAM": f"0x{ram_range[0]:X}-0x{ram_range[1]:X}",
        "SG_COIN": inputs["coin"], "SG_START": inputs["start"], "SG_FIRE": inputs["fire"],
        "SG_COIN_AT": str(coin_at), "SG_START_AT": str(start_at), "SG_END": str(start_at + play_frames),
        "SG_LEVEL": "0", "SG_PLANE": "", "SG_IDLE": "1" if idle else "0", "SG_EVERY": "60",
        **(extra_env or {}),
    }
    import os

    command = [str(mame / "mame.exe"), setname, "-skip_gameinfo", "-autoboot_script", str(script),
               "-video", "none", "-sound", "none", "-nothrottle"]
    if rompath:
        command += ["-rompath", rompath]
    log(f"sonda {setname}: Start al frame {start_at}, fine al frame {start_at + play_frames}")
    completed = subprocess.run(command, cwd=str(mame), env={**os.environ, **env}, capture_output=True, text=True,
                               errors="replace", timeout=3600)
    if not (out_dir / "frames.txt").is_file():
        raise RuntimeError(f"La sonda MAME non ha prodotto dati: {(completed.stdout + completed.stderr)[-500:]}")
    return load_run(out_dir, ram_range, coin_at, start_at, idle)


def write_report(path: Path, setname: str, ram_range: tuple[int, int], runs: list[ProbeRun],
                 candidates: list[dict]) -> None:
    path.write_text(json.dumps({
        "setname": setname,
        "ram": f"0x{ram_range[0]:X}-0x{ram_range[1]:X}",
        "runs": [{"coin_at": run.coin_at, "start_at": run.start_at, "dumps": int(run.frames.size)} for run in runs],
        "candidates": candidates,
    }, indent=2), encoding="utf-8")
