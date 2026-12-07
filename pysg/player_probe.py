"""Find the player's position (screen x and y) in the work RAM.

The probe (mame_probe/find_player.lua) starts a game with the set's cheats, then performs a known sequence of moves
(idle, right, left, jump...) and dumps the work RAM at every frame with the move in progress. The player's x is a
word that grows while the player moves right, shrinks while moving left and stays put during a jump or a crouch; its
y changes during a jump (or "up") and comes back, and stays put while walking. The moves come from the script, so
the labels are certain: nothing is guessed from the pictures.

Metal Slug (verified on the screenshots): x 0x100462, y 0x100464 (329 on the ground), in the player's object
(0x100400..., the same block as the cheats' invincibility 0x100485 and weapon 0x1004B1). The x is the screen x: when
the screen scrolls the player goes back towards the centre while the word of the camera does not change.
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import numpy as np

MIN_TRAVEL = 8               # pixels: a position moves at least this much during a move
MAX_COORDINATE = 0x400       # screen coordinates (with margins) are small numbers
SCREEN_WIDTH = 320           # Neo Geo; the family's probe data may give another (probe.screen_width)
SCREEN_MARGIN = 32
LAND_TOLERANCE = 4           # pixels: a jump in place may land this far from where it started (slopes)
HORIZONTAL = ("right", "left")
VERTICAL = ("jump", "up")


@dataclass(frozen=True)
class Segment:
    label: str
    first: int               # dump index
    last: int

    def has(self, *names: str) -> bool:
        return any(name in [part.rstrip("*!") for part in self.label.split("+")] for name in names)


@dataclass(frozen=True)
class PlayerRun:
    frames: np.ndarray       # frame number of each dump
    labels: list[str]
    words: np.ndarray        # (dumps, words) int32: big-endian 16-bit words of the RAM
    base: int

    def segments(self) -> list[Segment]:
        result, index = [], 0
        for label, group in groupby(self.labels):
            count = len(list(group))
            result.append(Segment(label, index, index + count - 1))
            index += count
        return result


def load_run(folder: Path, base: int) -> PlayerRun:
    rows = [line.split() for line in (folder / "frames.txt").read_text().splitlines() if line.strip()]
    raw = np.fromfile(folder / "ram.bin", ">u2")
    if not rows or raw.size % len(rows):
        raise ValueError(f"{folder}: {raw.size} RAM words for {len(rows)} dumps")
    return PlayerRun(np.array([int(row[0]) for row in rows]), [row[1] for row in rows],
                     raw.reshape(len(rows), -1).astype(np.int32), base)


def _net(run: PlayerRun, segment: Segment) -> np.ndarray:
    # the move takes effect a few frames after the input: the change is measured up to the end of the next move
    return run.words[min(segment.last + 1, len(run.labels) - 1)] - run.words[segment.first]


def x_candidates(run: PlayerRun, screen_width: int = SCREEN_WIDTH) -> list[dict]:
    """Words that grow in every "right" move, shrink in every "left" move and stay put in vertical moves. Words that
    never leave the screen (<= screen_width + SCREEN_MARGIN) come first: the screen x, not the x in the level
    (mslug2 keeps both; the level x keeps growing while the screen scrolls)."""
    segments = run.segments()
    rights = [s for s in segments if s.has("right") and not s.has("left")]
    lefts = [s for s in segments if s.has("left") and not s.has("right")]
    still = [s for s in segments if s.has(*VERTICAL, "down") and not s.has(*HORIZONTAL)]
    if not rights or not lefts:
        raise ValueError("the moves need at least one 'right' and one 'left'")
    words = run.words
    ok = np.ones(words.shape[1], bool)
    travel = np.zeros(words.shape[1], np.int64)
    for segment in rights:
        net = _net(run, segment)
        ok &= net > 0
        travel += net
    for segment in lefts:
        net = _net(run, segment)
        ok &= net < 0
        travel -= net
    for segment in still:
        chunk = words[segment.first:segment.last + 1]
        ok &= (chunk.max(0) - chunk.min(0)) < MIN_TRAVEL
    ok &= words.max(0) < MAX_COORDINATE
    ok &= travel >= MIN_TRAVEL * (len(rights) + len(lefts))
    on_screen = words.max(0) <= screen_width + SCREEN_MARGIN
    result = _ranked(run, ok, travel)
    for item in result:
        item["screen"] = bool(on_screen[(int(item["address"], 16) - run.base) // 2])
    return sorted(result, key=lambda item: not item["screen"])


def y_candidates(run: PlayerRun) -> list[dict]:
    """Words that change during every vertical move ("jump", "up") and come back (within LAND_TOLERANCE: on a slope
    the player lands a little higher or lower). Walking may move them too (dunes, stairs), but less than a jump;
    words that stay put while walking come first (flat ground)."""
    segments = run.segments()
    vertical = [s for s in segments if s.label in VERTICAL]
    walking = [s for s in segments if s.has(*HORIZONTAL) and not s.has(*VERTICAL)]
    if not vertical:
        raise ValueError("the moves need at least one 'jump' (or 'up')")
    words = run.words
    ok = words.max(0) < MAX_COORDINATE
    travel = np.zeros(words.shape[1], np.int64)
    smallest = np.full(words.shape[1], np.iinfo(np.int64).max)
    for segment in vertical:
        chunk = words[segment.first:min(segment.last + 30, len(run.labels) - 1) + 1].astype(np.int64)
        span = chunk.max(0) - chunk.min(0)
        ok &= span >= MIN_TRAVEL
        if segment.label == "jump":       # a jump lands about where it started
            ok &= np.abs(chunk[0] - chunk[-1]) <= LAND_TOLERANCE
        travel += span
        smallest = np.minimum(smallest, span)
    slope = np.zeros(words.shape[1], np.int64)
    for segment in walking:
        chunk = words[segment.first:segment.last + 1].astype(np.int64)
        slope = np.maximum(slope, chunk.max(0) - chunk.min(0))
    ok &= slope < smallest
    return [dict(item, flat=item.pop("_slope") == 0)
            for item in sorted(_ranked(run, ok, travel, slope), key=lambda item: item["_slope"] > 0)]


def _ranked(run: PlayerRun, ok: np.ndarray, travel: np.ndarray, extra: np.ndarray | None = None) -> list[dict]:
    result, seen = [], {}
    for index in np.nonzero(ok)[0]:
        series = run.words[:, index].tobytes()
        address = run.base + 2 * int(index)
        if series in seen:                 # copies of the same value (other objects that follow the player)
            seen[series]["copies"].append(f"0x{address:X}")
            continue
        item = {"address": f"0x{address:X}", "travel": int(travel[index]), "copies": []}
        if extra is not None:
            item["_slope"] = int(extra[index])
        seen[series] = item
        result.append(item)
    result.sort(key=lambda item: (-item["travel"], item["address"]))
    return result


def best_pair(xs: list[dict], ys: list[dict], max_distance: int = 0x20) -> tuple[dict, dict] | None:
    """The x and y that sit close together (fields of the same object), else None."""
    pairs = []
    for x in xs:
        for y in ys:
            for x_address in [x["address"], *x["copies"]]:
                for y_address in [y["address"], *y["copies"]]:
                    distance = abs(int(y_address, 16) - int(x_address, 16))
                    if 0 < distance <= max_distance:
                        pairs.append((distance, x_address, y_address, x, y))
    if not pairs:
        return None
    # a screen x first (see x_candidates), then the closest fields
    distance, x_address, y_address, x, y = min(pairs, key=lambda item: (not item[3].get("screen", True), item[0],
                                                                         item[1]))
    return {**x, "address": x_address}, {**y, "address": y_address}


def player_config(player_cfg: dict, probe_cfg: dict, player: int = 1) -> dict:
    """The probe inputs of one player: the family's probe.player data (player 1: the family's coin and Start) with,
    for player 2, its `p2` coin, Start, intro skip, keys and partner inputs (player 1 in the game too) on top."""
    config = {**player_cfg, "coin": probe_cfg.get("coin"), "start": probe_cfg.get("start")}
    config.pop("p2", None)
    if player == 2:
        p2 = player_cfg.get("p2")
        if not p2:
            raise ValueError("the family has no player 2 inputs (probe.player.p2)")
        config.update(p2)
    return config


def player_addresses(player: dict | None, number: int = 1) -> dict:
    """The addresses of player `number` in a profile's `player` (player 2 under "p2")."""
    player = player or {}
    if number == 2:
        return dict(player.get("p2") or {})
    return {key: value for key, value in player.items() if key != "p2"}


def probe(mame: Path, rompath: str | None, setname: str, ram_range: tuple[int, int], config: dict, out_dir: Path,
          script: Path, choice: int | None = None, shot_every: int = 0, players: str = "1") -> PlayerRun:
    """Runs the MAME probe. config: coin, start, skip (optional), keys {name: 'port|field'}, moves, coin_at,
    start_at, play_at."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if shot_every:
        (out_dir / "shots").mkdir(exist_ok=True)
    env = {
        "SG_OUT": str(out_dir).replace("\\", "/"),
        "SG_RAM": f"0x{ram_range[0]:X}-0x{ram_range[1]:X}",
        "SG_COIN": config["coin"], "SG_START": config["start"],
        "SG_KEYS": ";".join(f"{name}={spec}" for name, spec in config["keys"].items()),
        "SG_MOVES": config["moves"],
        "SG_COIN_AT": str(config.get("coin_at", 1200)), "SG_START_AT": str(config.get("start_at", 1300)),
        "SG_PLAY_AT": str(config.get("play_at", 2400)),
        "SG_LEVEL": "0", "SG_PLANE": "" if choice is None else str(choice),
        "SG_SHOT_EVERY": str(shot_every), "SG_PLAYERS": str(config.get("players") or players),
        "SG_PARTNER": config.get("partner", ""), "SG_PARTNER_FRAMES": str(config.get("partner_frames", 0)),
    }
    if config.get("skip"):
        env["SG_SKIP"] = config["skip"]
    command = [str(mame / "mame.exe"), setname, "-skip_gameinfo", "-autoboot_script", str(script),
               "-video", "none", "-sound", "none", "-nothrottle"]
    if rompath:
        command += ["-rompath", rompath]
    completed = subprocess.run(command, cwd=str(mame), env={**os.environ, **env}, capture_output=True, text=True,
                               errors="replace", timeout=3600,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not (out_dir / "frames.txt").is_file():
        raise RuntimeError(f"The MAME probe produced no data: {(completed.stdout + completed.stderr)[-500:]}")
    return load_run(out_dir, ram_range[0])


def write_report(path: Path, setname: str, run: PlayerRun, xs: list[dict], ys: list[dict], pair) -> None:
    path.write_text(json.dumps({
        "setname": setname,
        "moves": [{"move": s.label, "first_frame": int(run.frames[s.first]), "last_frame": int(run.frames[s.last])}
                  for s in run.segments()],
        "player": None if pair is None else {"x": pair[0]["address"], "y": pair[1]["address"]},
        "x_candidates": xs,
        "y_candidates": ys,
    }, indent=2), encoding="utf-8")
