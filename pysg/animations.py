"""Animations from dense captures: follow every object from one frame to the next and find its animations.

The sheets keep which patterns exist; here the order in time is kept too. Input: for every frame (consecutive frame
indexes, the VRAM saved at every frame) the objects on screen as `Item`s: a pattern id (same picture = same id),
the screen box, the palettes and the parts (groups of columns whose tiles are close in ROM: an artist's frames of
one body part are stored together, e.g. Marco's legs 0x12DE2... and torso 0x131CD...).

- entities are followed by palette and overlap, not by hardware sprite numbers (Metal Slug swaps two blocks of
  sprites at every update);
- a cycle is the shortest sequence of patterns that repeats at least twice in a row (a walk, a spinning plank);
  the parts of an entity are analysed on their own too (legs walk while the torso shoots);
- a one-shot animation is the run of distinct last poses of an entity that disappears (explosions, dust);
- with a move probe (pysg moveset) the player's poses are grouped by the move that was performed.

Durations are in frames (the game's own timing; Metal Slug updates its graphics at 30 fps: 2 frames at least).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MIN_OVERLAP = 0.3          # share of the smaller box two boxes of one entity overlap in consecutive frames
MAX_AREA_RATIO = 2.5       # an entity does not grow or shrink more than this from one frame to the next
MAX_CYCLE = 16             # longest cycle (poses)
PART_CHAIN_DISTANCE = 1024 # a part follows the part of the previous frame with the nearest ROM codes
MIN_TRACK_FRAMES = 30      # shorter tracks: no part analysis
MAX_ENDING = 16
MIN_ENDING = 4
VANISHED_FRAMES = 30       # the player missing this long: a death (or a scene change), not a blink
PLAYER_PALETTE_SHARE = 0.5 # a palette is the player's when seen at least this share as often as the most seen


@dataclass(frozen=True)
class Item:
    pattern: int
    x: int
    y: int
    w: int
    h: int
    palettes: frozenset
    parts: tuple = ()      # ((pattern, median tile code), ...)

    def overlap(self, other: "Item") -> float:
        ix = min(self.x + self.w, other.x + other.w) - max(self.x, other.x)
        iy = min(self.y + self.h, other.y + other.h) - max(self.y, other.y)
        return max(0, ix) * max(0, iy) / max(1, min(self.w * self.h, other.w * other.h))


@dataclass
class Animation:
    kind: str              # "cycle" | "part_cycle" | "one_shot" | "move"
    patterns: tuple
    durations: tuple
    count: int = 1         # repetitions (cycles) or occurrences (one-shots)
    example: tuple = ()    # ((frame index, Item), ...) one occurrence of each pose, for rendering
    name: str = ""


def track_entities(frames: list[tuple[int, list[Item]]]) -> list[list[tuple[int, Item]]]:
    """Tracks of entities: an item continues the item of the previous frame that shares a palette and overlaps it
    most (greedy, each item at most once)."""
    tracks: list[list[tuple[int, Item]]] = []
    open_tracks: dict[int, int] = {}
    previous: list[Item] = []
    previous_index = None
    for index, items in frames:
        assigned = {}
        if previous_index is not None and index == previous_index + 1:
            pairs = []
            for i, item in enumerate(items):
                for j, before in enumerate(previous):
                    if item.palettes & before.palettes and similar_size(item, before):
                        overlap = item.overlap(before)
                        if overlap > MIN_OVERLAP:
                            pairs.append((-overlap, i, j))
            used_i, used_j = set(), set()
            for _, i, j in sorted(pairs):
                if i not in used_i and j not in used_j and j in open_tracks:
                    used_i.add(i); used_j.add(j)
                    assigned[i] = open_tracks[j]
        open_tracks = {}
        for i, item in enumerate(items):
            track = assigned.get(i)
            if track is None:
                track = len(tracks)
                tracks.append([])
            tracks[track].append((index, item))
            open_tracks[i] = track
        previous, previous_index = items, index
    return tracks


def similar_size(a: Item, b: Item) -> bool:
    """A helicopter that drops a bomb of the same palette: the bomb is not the helicopter of the next frame."""
    area_a, area_b = max(1, a.w * a.h), max(1, b.w * b.h)
    return max(area_a, area_b) <= MAX_AREA_RATIO * min(area_a, area_b)


def runs(sequence: list[tuple[int, int]]) -> list[list[int]]:
    """[(frame index, pattern)] -> [[pattern, frames, first index, last index]] (a gap breaks a run)."""
    result: list[list[int]] = []
    for index, pattern in sequence:
        if result and result[-1][0] == pattern and index == result[-1][3] + 1:
            result[-1][1] += 1
            result[-1][3] = index
        else:
            result.append([pattern, 1, index, index])
    return result


def find_cycles(sequence: list[tuple[int, int]]) -> list[tuple[tuple, tuple, int, tuple]]:
    """Cycles in a sequence of poses: (patterns rotated to start at the smallest id, durations of the first
    repetition in the same order, repetitions, frame index of each pose of the first repetition in the same order).
    The shortest period wins, so a pose may come back inside a cycle (breathing: 1 2 3 2)."""
    seq = runs(sequence)
    patterns = [run[0] for run in seq]
    found = []
    i = 0
    while i < len(patterns):
        match = None
        for period in range(2, MAX_CYCLE + 1):
            repetitions = 0
            while (i + (repetitions + 1) * period <= len(patterns)
                   and patterns[i + repetitions * period:i + (repetitions + 1) * period] == patterns[i:i + period]):
                repetitions += 1
            if repetitions >= 2 and len(set(patterns[i:i + period])) >= 2:
                match = (period, repetitions)
                break
        if match:
            period, repetitions = match
            cycle = tuple(patterns[i:i + period])
            durations = tuple(run[1] for run in seq[i:i + period])
            starts = tuple(run[2] for run in seq[i:i + period])
            shift = cycle.index(min(cycle))
            found.append((cycle[shift:] + cycle[:shift], durations[shift:] + durations[:shift], repetitions,
                          starts[shift:] + starts[:shift]))
            i += period * repetitions
        else:
            i += 1
    return found


def part_chains(track: list[tuple[int, Item]]) -> list[list[tuple[int, int]]]:
    """Inside an entity track, the sequences of each part: a part follows the part of the previous frame whose
    median tile code is nearest (legs stay legs, the torso stays the torso)."""
    chains: list[list[tuple[int, int]]] = []
    open_chains: list[tuple[int, int]] = []          # (chain, median code)
    for index, item in track:
        new_open, taken = [], set()
        for pattern, median in item.parts:
            options = [(abs(median - code), k, chain) for k, (chain, code) in enumerate(open_chains) if k not in taken]
            best = min(options) if options else None
            if best and best[0] <= PART_CHAIN_DISTANCE:
                taken.add(best[1])
                chain = best[2]
            else:
                chain = len(chains)
                chains.append([])
            chains[chain].append((index, pattern))
            new_open.append((chain, median))
        open_chains = new_open
    return chains


def ending(track: list[tuple[int, Item]]) -> list[list[int]] | None:
    """The distinct last poses of a track (runs), when there are at least MIN_ENDING."""
    tail: list[list[int]] = []
    for run in reversed(runs([(index, item.pattern) for index, item in track])):
        if any(run[0] == other[0] for other in tail):
            break
        tail.insert(0, run)
        if len(tail) == MAX_ENDING:
            break
    return tail if len(tail) >= MIN_ENDING else None




def collect(frames: list[tuple[int, list[Item]]], part_patterns: dict | None = None) -> dict[str, list[Animation]]:
    """Cycles of whole entities and of their parts, and one-shot animations, over consecutive frames."""
    last_index = frames[-1][0] if frames else 0
    tracks = track_entities(frames)
    cycles: dict[tuple, Animation] = {}
    durations: dict[tuple, Counter] = defaultdict(Counter)

    def add(kind, cycle, duration, repetitions, example):
        key = (kind, cycle)
        if key not in cycles:
            cycles[key] = Animation(kind, cycle, duration, 0, example)
        cycles[key].count += repetitions
        durations[key][duration] += repetitions

    endings: dict[tuple, Animation] = {}
    for track in tracks:
        items = dict(track)
        for cycle, duration, repetitions, starts in find_cycles([(index, item.pattern) for index, item in track]):
            add("cycle", cycle, duration, repetitions, tuple((index, items[index]) for index in starts))
        if len(track) >= MIN_TRACK_FRAMES and any(len(item.parts) > 1 for _, item in track):
            for chain in part_chains(track):
                for cycle, duration, repetitions, starts in find_cycles(chain):
                    example = tuple((index, Item(pattern, items[index].x, items[index].y, 0, 0, frozenset()))
                                    for pattern, index in zip(cycle, starts))
                    add("part_cycle", cycle, duration, repetitions, example)
        if track[-1][0] < last_index - 1:
            tail = ending(track)
            if tail:
                patterns = tuple(run[0] for run in tail)
                if patterns in endings:
                    endings[patterns].count += 1
                else:
                    endings[patterns] = Animation("one_shot", patterns, tuple(run[1] for run in tail), 1,
                                                  tuple((run[2], items[run[2]]) for run in tail))
    for key, animation in cycles.items():
        animation.durations = durations[key].most_common(1)[0][0]
    result = {
        "cycles": sorted((a for a in cycles.values() if a.kind == "cycle"), key=_richness),
        "part_cycles": sorted((a for a in cycles.values() if a.kind == "part_cycle"), key=_richness),
        "one_shots": sorted(endings.values(), key=lambda a: (-a.count, -len(a.patterns))),
    }
    return result


def _richness(animation: Animation) -> tuple:
    """More distinct poses first (a walk before a two-pose flicker), then the most seen."""
    return -len(set(animation.patterns)), -animation.count


def player_moves(frames: list[tuple[int, list[Item]]], player_x: dict[int, int], moves: dict[int, str],
                 min_size: int = 24, max_size: int = 160) -> list[Animation]:
    """The player's poses for each performed move (pysg moveset). The player is the entity whose box holds the
    player's x from the RAM; candidates without the player's usual palettes (an enemy passing by, an effect) are
    replaced by the nearest one that has them. Each move becomes its cycle when it has one, else its poses."""
    def candidates(items, x):
        return [item for item in items if item.x - 4 <= x <= item.x + item.w + 4
                and min_size <= item.w <= max_size and min_size <= item.h <= max_size]

    chosen = []
    for index, items in frames:
        x = player_x.get(index)
        hits = candidates(items, x) if x is not None else []
        if hits:
            chosen.append((index, items, min(hits, key=lambda item: abs(item.x + item.w / 2 - x))))
    if not chosen:
        return []
    palettes = Counter(palette for _, _, item in chosen for palette in item.palettes)
    # the player's palettes: the most frequent one and those nearly as frequent (not a share of all frames: after a
    # death or on a continue screen other objects sit at the player's x for a long time)
    top = max(palettes.values())
    usual = {palette for palette, count in palettes.items() if count >= PLAYER_PALETTE_SHARE * top}
    poses = []
    for index, items, item in chosen:
        if not item.palettes & usual:
            hits = [other for other in candidates(items, player_x[index]) if other.palettes & usual]
            if not hits:
                continue
            item = min(hits, key=lambda other: abs(other.x + other.w / 2 - player_x[index]))
        poses.append((index, item))
    by_move: dict[str, list[tuple[int, Item]]] = defaultdict(list)
    order: list[str] = []
    for index, item in poses:
        move = moves.get(index, "idle")
        if move not in by_move:
            order.append(move)
        by_move[move].append((index, item))
    move_segments: dict[str, list[tuple[int, int]]] = defaultdict(list)     # contiguous frames of each move
    for index in sorted(moves):
        move = moves[index]
        segments = move_segments[move]
        if segments and segments[-1][1] == index - 1:
            segments[-1] = (segments[-1][0], index)
        else:
            segments.append((index, index))
    result = []
    for move in order:
        track = by_move[move]
        items = dict(track)
        cycles = find_cycles([(index, item.pattern) for index, item in track])
        if cycles:
            cycle, duration, repetitions, starts = max(cycles, key=lambda c: (c[2] * len(c[0]), len(c[0])))
            result.append(Animation("move", cycle, duration, repetitions,
                                    tuple((index, items[index]) for index in starts), move))
        else:
            sequence = runs([(index, item.pattern) for index, item in track])
            seen, kept = set(), []
            for run in sequence:
                if run[0] not in seen:
                    seen.add(run[0])
                    kept.append(run)
            kept = kept[:MAX_ENDING * 2]
            result.append(Animation("move", tuple(run[0] for run in kept), tuple(run[1] for run in kept), 1,
                                    tuple((run[2], items[run[2]]) for run in kept), move))
        # the player vanished during the move (death, then the next life): the last poses before each disappearance
        endings = {}
        for segment in move_segments[move]:
            inside = [(index, item) for index, item in track if segment[0] <= index <= segment[1]]
            for piece in pieces(inside, VANISHED_FRAMES)[:-1]:     # each piece but the last ends with a vanishing
                tail = ending(piece)
                if tail:
                    patterns = tuple(run[0] for run in tail)
                    if patterns not in endings:
                        endings[patterns] = Animation("move", patterns, tuple(run[1] for run in tail), 0,
                                                      tuple((run[2], items[run[2]]) for run in tail), f"{move}_end")
                    endings[patterns].count += 1
        result += sorted(endings.values(), key=lambda animation: -animation.count)
    return result


def pieces(track: list[tuple[int, Item]], gap: int) -> list[list[tuple[int, Item]]]:
    """A track split where `gap` or more frames are missing."""
    result: list[list[tuple[int, Item]]] = []
    for index, item in track:
        if not result or index - result[-1][-1][0] > gap:
            result.append([])
        result[-1].append((index, item))
    return result


def save_apng(path: Path, images: list[np.ndarray], durations: tuple, offsets: list[tuple[int, int]] | None = None,
              fps: float = 60.0, scale: int = 1) -> None:
    """Animated PNG with real alpha: `images` (h, w) uint32 ARGB placed at `offsets` (x, y) on a common canvas,
    each shown for its duration in frames; loops forever."""
    from PIL import Image

    if offsets is None:
        offsets = [(0, 0)] * len(images)
    left = min(x for x, _ in offsets)
    top = min(y for _, y in offsets)
    width = max(x - left + image.shape[1] for image, (x, _) in zip(images, offsets))
    height = max(y - top + image.shape[0] for image, (_, y) in zip(images, offsets))
    pictures = []
    for image, (x, y) in zip(images, offsets):
        canvas = np.zeros((height, width), np.uint32)
        canvas[y - top:y - top + image.shape[0], x - left:x - left + image.shape[1]] = image
        rgba = np.stack([(canvas >> 16) & 255, (canvas >> 8) & 255, canvas & 255, canvas >> 24], -1).astype(np.uint8)
        picture = Image.fromarray(rgba, "RGBA")
        if scale > 1:
            picture = picture.resize((width * scale, height * scale), Image.NEAREST)
        pictures.append(picture)
    path.parent.mkdir(parents=True, exist_ok=True)
    pictures[0].save(path, save_all=True, append_images=pictures[1:], loop=0, disposal=1, blend=0,
                     duration=[max(1, round(1000 * frames / fps)) for frames in durations], default_image=False)
