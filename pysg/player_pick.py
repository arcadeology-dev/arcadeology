"""The player's position in RAM from a character the user points at.

A dense capture of a stretch of a recorded game keeps, for every frame, the VRAM and the work RAM. The user clicks a
character on one frame: the entity under the click is followed through the stretch (animations.track_entities) and
the RAM words that move with it are the candidates for its x (centre of the box) and y (bottom of the box, the feet;
counted up or down the screen). Unlike the move probe this needs no inputs: it works for any character of any game
whose sprites the engine reads, whatever moves the player made in the stretch.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .animations import Item, track_entities

MIN_TRACK_FRAMES = 60      # a shorter track says too little about which word follows it
MIN_MOVE = 16              # pixels: the character must move at least this much, else every still word fits
MAX_LAG = 3                # RAM written up to this many frames before/after the sprites
MAX_SPREAD = 12            # mean distance (pixels) between word and box allowed for a candidate
CLOSE = {"x": 16, "y": 4}   # pixels: a word "with" the box in a frame (the box centre moves with the pose:
                           # an arm or a gun held out; the feet stay put)
CLOSE_SHARE = 0.9          # ... in at least this share of the frames
FAR = 64                   # distances are counted up to this (one wild frame does not sink a word)
PAIR_DISTANCE = 0x20       # x and y of the same object sit this close in RAM
PAIR_TOLERANCE = 1.0       # pixels of combined spread within which the closest pair wins
TOP = 5


@dataclass(frozen=True)
class Candidate:
    address: int
    sign: int              # +1: grows with the screen coordinate, -1: grows the other way (y counted upwards)
    offset: int            # word = sign * screen + offset (median)
    spread: float          # mean distance from that line, pixels
    lag: int               # RAM frame = sprite frame + lag
    frames: int

    def as_dict(self) -> dict:
        return {"address": f"0x{self.address:X}", "sign": self.sign, "offset": self.offset,
                "spread": round(self.spread, 2), "lag": self.lag, "frames": self.frames}


def item_at(items: list[Item], x: int, y: int) -> Item | None:
    """The smallest item whose box holds the point (the character, not the vehicle around it)."""
    inside = [item for item in items if item.x <= x < item.x + item.w and item.y <= y < item.y + item.h]
    return min(inside, key=lambda item: item.w * item.h) if inside else None


def picked_track(frames: list[tuple[int, list[Item]]], index: int, x: int, y: int) -> list[tuple[int, Item]]:
    """The track of the entity under (x, y) on frame `index`; [] if nothing is there."""
    items = dict(frames).get(index)
    if not items:
        return []
    target = item_at(items, x, y)
    if target is None:
        return []
    for track in track_entities(frames):
        if (index, target) in track:
            return track
    return []


def candidates(track: list[tuple[int, Item]], ram, base: int, axis: str) -> list[Candidate]:
    """RAM words that follow the track's x (box centre) or y (box bottom), best first.

    `ram[index]` = the work RAM bytes of frame `index` (16-bit little-endian words from `base`), `ram.has(index)`
    tells whether that frame was saved."""
    screen = {index: (item.x + item.w / 2 if axis == "x" else item.y + item.h) for index, item in track}
    saved = sorted({index + lag for index in screen for lag in range(-MAX_LAG, MAX_LAG + 1) if ram.has(index + lag)})
    if not saved:
        return []
    table = np.stack([np.frombuffer(bytes(ram[index]), "<u2") for index in saved])
    row = {index: number for number, index in enumerate(saved)}
    # quick filter on the whole RAM: words that move and go up and down with the character (|correlation| high);
    # the exact (median) test then runs on these few columns only
    indexes = [index for index in screen if index in row]
    values = np.array([screen[index] for index in indexes], np.float64)
    if len(indexes) < MIN_TRACK_FRAMES or values.max() - values.min() < MIN_MOVE:
        return []
    sample = table[[row[index] for index in indexes]].astype(np.float64)
    moving = (sample.max(0) - sample.min(0)) >= MIN_MOVE
    centred = sample - sample.mean(0)
    target = values - values.mean()
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = (centred * target[:, None]).sum(0) / np.sqrt((centred ** 2).sum(0) * (target ** 2).sum())
    columns = np.flatnonzero(moving & (np.abs(np.nan_to_num(correlation)) >= 0.5))
    if not len(columns):
        return []
    table = table[:, columns].astype(np.int64)
    best: dict[tuple[int, int], Candidate] = {}
    for lag in range(-MAX_LAG, MAX_LAG + 1):
        indexes = [index for index in screen if index + lag in row]
        if len(indexes) < MIN_TRACK_FRAMES:
            continue
        values = np.array([screen[index] for index in indexes])
        if values.max() - values.min() < MIN_MOVE:
            continue
        words = table[[row[index + lag] for index in indexes]]
        for sign in (1, -1):
            offsets = words - sign * values[:, None]
            middle = np.median(offsets, axis=0)
            distance = np.abs(offsets - middle)
            # the mean (not the median) distance: a character standing on the ground most of the stretch makes any
            # word that is still most of the time look like its y; its few jumps must count
            spread = np.minimum(distance, FAR).mean(axis=0)
            close = (distance <= CLOSE[axis]).mean(axis=0) >= CLOSE_SHARE
            moving = (words.max(0) - words.min(0)) >= MIN_MOVE
            for word in np.flatnonzero(moving & close & (spread <= MAX_SPREAD)):
                candidate = Candidate(base + 2 * int(columns[word]), sign, int(middle[word]), float(spread[word]),
                                      lag, len(indexes))
                key = (candidate.address, sign)
                if key not in best or (candidate.spread, abs(lag)) < (best[key].spread, abs(best[key].lag)):
                    best[key] = candidate
    return sorted(best.values(), key=lambda c: (c.spread, abs(c.lag), c.address))


def best_pair(xs: list[Candidate], ys: list[Candidate]) -> tuple[Candidate, Candidate] | None:
    """The best x and y close together in RAM (fields of the same object): smallest combined spread."""
    pairs = [(x.spread + y.spread, abs(x.address - y.address), x, y) for x in xs[:50] for y in ys[:50]
             if 0 < abs(x.address - y.address) <= PAIR_DISTANCE]
    if not pairs:
        return None
    # games keep copies of the position (other objects, the copy made for drawing): among the pairs about as good as
    # the best, the closest fields (the same object: Metal Slug's x and y are 4 bytes apart), then the copy written
    # first (lowest lag: the game's own value, the others are copied from it)
    best = min(pair[0] for pair in pairs)
    _, _, x, y = min((pair for pair in pairs if pair[0] <= best + PAIR_TOLERANCE),
                     key=lambda pair: (pair[1], pair[2].lag + pair[3].lag, pair[0], pair[2].address))
    return x, y


def find_player(frames: list[tuple[int, list[Item]]], ram, base: int, index: int, x: int, y: int) -> dict:
    """Report for the click: the track followed and the x/y candidates; `pair` = the chosen addresses, None when no
    pair of words follows the character."""
    track = picked_track(frames, index, x, y)
    report = {"frame": index, "click": [x, y], "track_frames": len(track), "pair": None, "x": [], "y": []}
    if len(track) < MIN_TRACK_FRAMES:
        report["error"] = "short_track" if track else "nothing_there"
        return report
    xs, ys = candidates(track, ram, base, "x"), candidates(track, ram, base, "y")
    report["x"], report["y"] = [c.as_dict() for c in xs[:TOP]], [c.as_dict() for c in ys[:TOP]]
    pair = best_pair(xs, ys)
    if pair is None:
        report["error"] = "no_pair"
    else:
        report["pair"] = {"x": pair[0].as_dict(), "y": pair[1].as_dict()}
    return report
