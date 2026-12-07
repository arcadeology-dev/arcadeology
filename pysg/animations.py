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
PART_CHAIN_DISTANCE = 24   # pixels: a part follows the part of the previous frame nearest to its place
MIN_TRACK_FRAMES = 30      # shorter tracks: no part analysis
MAX_ENDING = 16
MIN_ENDING = 4
NEAR_SIZE = 4              # pixels two poses of near-duplicate animations may differ in width or height
NEAR_MATCH = 0.9           # average share of matching opaque pixels over the poses of near-duplicates
NEAR_POSE = 0.4            # ... and the least for any one pose
MIN_PIXELS = 40            # opaque pixels of an animation's largest pose (unscaled): fewer = sparks, specks
MIN_ACTION = 4             # distinct poses of an action (a jump, a shot, a turn) between cycles
MIN_ACTION_COUNT = 2       # ... seen at least this many times the same: a real action is played the same way each
                           # time, a free mix of moves almost never repeats
VANISHED_FRAMES = 30       # the player missing this long: a death (or a scene change), not a blink
FEET_TOLERANCE = 20        # the bottom of the player's box at most this much below the feet line from the RAM y
FEET_ABOVE = 32            # ... or this much above it (a torso drawn apart from the legs)
FEET_MIN_SAMPLES = 60
FIRST_MOVE_FRAMES = 600    # the player's palettes are learnt on (at most) these first frames of the first move
TELEPORT_X = 64
MIN_PIECE_FRAMES = 60      # a stretch of the player shorter than this does not end with a death            # the player's RAM x jumping this far between two frames: the next life (respawn)
PLAYER_PALETTE_SHARE = 0.5 # a palette is the player's when seen at least this share as often as the most seen


@dataclass(frozen=True)
class Item:
    pattern: int
    x: int
    y: int
    w: int
    h: int
    palettes: frozenset
    parts: tuple = ()      # ((pattern, dx, dy), ...): dx = part centre - entity centre, dy = part bottom - entity
                           # bottom (pixels)

    def overlap(self, other: "Item") -> float:
        ix = min(self.x + self.w, other.x + other.w) - max(self.x, other.x)
        iy = min(self.y + self.h, other.y + other.h) - max(self.y, other.y)
        return max(0, ix) * max(0, iy) / max(1, min(self.w * self.h, other.w * other.h))


@dataclass
class Animation:
    kind: str              # "cycle" | "part_cycle" | "action" | "one_shot" | "move"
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
    for i, period, repetitions in cycle_spans(patterns):
        cycle = tuple(patterns[i:i + period])
        durations = tuple(run[1] for run in seq[i:i + period])
        starts = tuple(run[2] for run in seq[i:i + period])
        shift = cycle.index(min(cycle))
        found.append((cycle[shift:] + cycle[:shift], durations[shift:] + durations[:shift], repetitions,
                      starts[shift:] + starts[:shift]))
    return found


def cycle_spans(patterns: list[int]) -> list[tuple[int, int, int]]:
    """Where the poses repeat: (first run, period, repetitions) over a list of run patterns, left to right."""
    spans = []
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
            spans.append((i, *match))
            i += match[0] * match[1]
        else:
            i += 1
    return spans


def actions(sequence: list[tuple[int, int]], end: int | None = None, cycle_poses: set | None = None
            ) -> list[list[list[int]]]:
    """Animations played once in the middle of an entity's life (a jump, a turn, a grenade throw): the poses
    between its cycles, cut where a pose comes back (that starts a new action) and where frames are missing.
    `end`: frame index where the track's final animation (one-shot) begins; the poses from there are left out.
    `cycle_poses`: poses of any cycle found anywhere; they are not part of an action (a run broken by a turn
    is still the run). Each action is a list of runs [pattern, frames, first index, last index] with at least
    MIN_ACTION poses. `sequence`: [(frame index, pattern)] of an entity or of one of its parts."""
    seq = [run for run in runs(sequence) if end is None or run[2] < end]
    covered = set()
    for i, period, repetitions in cycle_spans([run[0] for run in seq]):
        covered.update(range(i, i + period * repetitions))
    covered.update(number for number, run in enumerate(seq) if run[0] in (cycle_poses or ()))
    found, current = [], []

    def close():
        if len(current) >= MIN_ACTION:
            found.append(list(current))
        current.clear()

    for number, run in enumerate(seq):
        if number in covered or (current and run[2] != current[-1][3] + 1):
            close()
            if number in covered:
                continue
        if any(run[0] == other[0] for other in current):
            close()
        current.append(run)
        if len(current) == MAX_ENDING:
            close()
    close()
    return found


def part_chains(track: list[tuple[int, Item]]) -> list[list[tuple[int, int]]]:
    """Inside an entity track, the sequences of each part: a part follows the part of the previous frame nearest to
    its place relative to the feet (legs stay legs, the torso stays the torso, whatever their tile codes)."""
    chains: list[list[tuple[int, int]]] = []
    open_chains: list[tuple[int, int, int]] = []          # (chain, dx, dy)
    for index, item in track:
        options = sorted((abs(dx - cdx) + abs(dy - cdy), p, k)
                         for p, (_, dx, dy) in enumerate(item.parts)
                         for k, (_, cdx, cdy) in enumerate(open_chains))
        chosen, taken = {}, set()
        for distance, p, k in options:
            if distance <= PART_CHAIN_DISTANCE and p not in chosen and k not in taken:
                chosen[p] = open_chains[k][0]
                taken.add(k)
        new_open = []
        for p, (pattern, dx, dy) in enumerate(item.parts):
            chain = chosen.get(p)
            if chain is None:
                chain = len(chains)
                chains.append([])
            chains[chain].append((index, pattern))
            new_open.append((chain, dx, dy))
        open_chains = new_open
    return chains


def ending(track: list[tuple[int, Item]]) -> list[list[int]] | None:
    """The distinct last poses of a track (runs), when there are at least MIN_ENDING. A pose that blinks (shown,
    hidden, shown again: a body before it vanishes) counts once, with its frames added up."""
    tail: list[list[int]] = []
    for run in reversed(runs([(index, item.pattern) for index, item in track])):
        if tail and run[0] == tail[0][0]:
            tail[0] = [run[0], tail[0][1] + run[1], run[2], tail[0][3]]
            continue
        if any(run[0] == other[0] for other in tail):
            break
        tail.insert(0, run)
        if len(tail) == MAX_ENDING:
            break
    return tail if len(tail) >= MIN_ENDING else None




def collect(frames: list[tuple[int, list[Item]]], part_patterns: dict | None = None) -> dict[str, list[Animation]]:
    """Cycles of whole entities and of their parts, actions (played once between cycles) and one-shot animations
    (the last poses before an entity vanishes), over consecutive frames."""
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
    once: dict[tuple, Animation] = {}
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
        tail = ending(track) if track[-1][0] < last_index - 1 else None
        if tail:
            patterns = tuple(run[0] for run in tail)
            if patterns in endings:
                endings[patterns].count += 1
            else:
                endings[patterns] = Animation("one_shot", patterns, tuple(run[1] for run in tail), 1,
                                              tuple((run[2], items[run[2]]) for run in tail))
    # actions: of the whole entity, or part by part for an entity drawn in parts (torso and legs: each torso pose
    # with each leg pose would make an action of nearly every frame)
    cycle_poses = {pattern for _, cycle in cycles for pattern in cycle}
    for track in tracks:
        items = dict(track)
        tail = ending(track) if track[-1][0] < last_index - 1 else None
        end = tail[0][2] if tail else None
        if len(track) >= MIN_TRACK_FRAMES and any(len(item.parts) > 1 for _, item in track):
            sequences = [(chain, True) for chain in part_chains(track)]
        else:
            sequences = [([(index, item.pattern) for index, item in track], False)]
        for sequence, part in sequences:
            for action in actions(sequence, end, cycle_poses):
                patterns = tuple(run[0] for run in action)
                if patterns in once:
                    once[patterns].count += 1
                    continue
                example = tuple((run[2], Item(run[0], items[run[2]].x, items[run[2]].y, 0, 0, frozenset())
                                 if part else items[run[2]]) for run in action)
                once[patterns] = Animation("action", patterns, tuple(run[1] for run in action), 1, example)
    for key, animation in cycles.items():
        animation.durations = durations[key].most_common(1)[0][0]
    result = {
        "cycles": sorted((a for a in cycles.values() if a.kind == "cycle"), key=_richness),
        "actions": sorted((a for a in once.values() if a.count >= MIN_ACTION_COUNT),
                          key=lambda a: (-a.count, -len(a.patterns))),
        "part_cycles": sorted((a for a in cycles.values() if a.kind == "part_cycle"), key=_richness),
        "one_shots": sorted(endings.values(), key=lambda a: (-a.count, -len(a.patterns))),
    }
    return result


def trimmed(image: np.ndarray) -> np.ndarray:
    """An ARGB pose without its transparent margins."""
    ys, xs = np.nonzero(image >> 24)
    return image[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(ys) else image[:0, :0]


def pose_match(a: np.ndarray, b: np.ndarray) -> float:
    """Share of the opaque pixels of two trimmed poses that are the same colour, the poses set on their feet
    (bottom centre); 0 when their sizes differ by more than NEAR_SIZE pixels."""
    if abs(a.shape[0] - b.shape[0]) > NEAR_SIZE or abs(a.shape[1] - b.shape[1]) > NEAR_SIZE:
        return 0.0
    height, width = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    canvases = []
    for pose in (a, b):
        canvas = np.zeros((height, width), np.uint32)
        left = (width - pose.shape[1]) // 2
        canvas[height - pose.shape[0]:, left:left + pose.shape[1]] = pose
        canvases.append(canvas)
    first, second = canvases
    opaque = ((first >> 24) > 0) | ((second >> 24) > 0)
    return float(((first == second) & opaque).sum() / max(1, opaque.sum()))


def near_duplicate(a: list[np.ndarray], b: list[np.ndarray], cycle: bool) -> bool:
    """The same animation with small differences: as many poses, each matching (NEAR_MATCH on average, none below
    NEAR_POSE), possibly mirrored as a whole (the same move to the other side) and, for a cycle, from another
    starting pose."""
    if len(a) != len(b) or not a:
        return False
    a = [trimmed(image) for image in a]
    for side in (b, [image[:, ::-1] for image in b]):
        side = [trimmed(image) for image in side]
        for shift in range(len(side) if cycle else 1):
            scores = [pose_match(x, y) for x, y in zip(a, side[shift:] + side[:shift])]
            if min(scores) >= NEAR_POSE and sum(scores) / len(scores) >= NEAR_MATCH:
                return True
    return False


def too_small(images: list[np.ndarray]) -> bool:
    """Sparks and specks of debris: the largest pose (ARGB) has fewer than MIN_PIXELS opaque pixels."""
    return max((int(((image >> 24) > 0).sum()) for image in images), default=0) < MIN_PIXELS


def _richness(animation: Animation) -> tuple:
    """More distinct poses first (a walk before a two-pose flicker), then the most seen."""
    return -len(set(animation.patterns)), -animation.count


def player_moves(frames: list[tuple[int, list[Item]]], player_x: dict[int, int], moves: dict[int, str],
                 min_size: int = 24, max_size: int = 160, player_y: dict[int, int] | None = None) -> list[Animation]:
    """The player's poses for each performed move (pysg moveset). The player is the entity whose box holds the
    player's x from the RAM; candidates without the player's usual palettes (an enemy passing by, an effect) are
    replaced by the nearest one that has them. With the player's RAM y the bottom of the box must also be where the
    feet are (see feet_line): a marker over the head ("P2") or a helicopter above is not the player. Each move becomes
    its cycle when it has one, else its poses."""
    feet: tuple[int, int] | None = None

    def candidates(items, x, index=None):
        found = [item for item in items if item.x - 4 <= x <= item.x + item.w + 4
                 and min_size <= item.w <= max_size and min_size <= item.h <= max_size]
        if feet is not None and index in player_y:
            line = feet[0] + feet[1] * player_y[index]
            # a body part (a torso over separate legs) may end a little above the feet; a marker over the head or a
            # helicopter ends far above them
            found = [item for item in found if line - FEET_ABOVE <= item.y + item.h <= line + FEET_TOLERANCE]
        return found

    def choose():
        result = []
        for index, items in frames:
            x = player_x.get(index)
            hits = candidates(items, x, index) if x is not None else []
            if hits:
                result.append((index, items, min(hits, key=lambda item: abs(item.x + item.w / 2 - x))))
        return result

    def usual_palettes(chosen) -> set:
        # from the first move (the probe starts standing still): later the other player may walk by for long
        first = [entry for entry in chosen[:FIRST_MOVE_FRAMES]
                 if moves.get(entry[0]) == moves.get(chosen[0][0])]
        if len(first) >= FEET_MIN_SAMPLES:
            chosen = first
        palettes = Counter(palette for _, _, item in chosen for palette in item.palettes)
        top = max(palettes.values())
        return {palette for palette, count in palettes.items() if count >= PLAYER_PALETTE_SHARE * top}

    chosen = choose()
    if not chosen:
        return []
    # the player's palettes: the most frequent one and those nearly as frequent (not a share of all frames: after a
    # death or on a continue screen other objects sit at the player's x for a long time)
    usual_all = usual_palettes(chosen)
    if player_y:
        feet = feet_line([(item, player_y[index]) for index, _, item in chosen
                          if index in player_y and item.palettes & usual_all])
        if feet is not None:
            chosen = choose()
            if not chosen:
                return []
            usual_all = usual_palettes(chosen)
    # a life where none of the usual palettes is seen got other palette slots (Metal Slug gives each life of player
    # 2 new ones, a few per body part): it is left out, the objects at the player's x there cannot be told apart
    lives = [0]
    for (before, _, _), (after, _, _) in zip(chosen, chosen[1:]):
        lives.append(lives[-1] + jumped(player_x, before, after))
    seen_lives = {number for (index, items, _), number in zip(chosen, lives)
                  if any(other.palettes & usual_all for other in candidates(items, player_x[index], index))}
    usual_of = {life: usual_all if life in seen_lives else set() for life in set(lives)}
    poses = []
    for (index, items, item), life in zip(chosen, lives):
        usual = usual_of[life]
        if not item.palettes & usual:
            hits = [other for other in candidates(items, player_x[index], index) if other.palettes & usual]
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
            # each piece but the last ends with a vanishing or with a jump to where the next life starts; the last
            # too when the player is missing from there to the end of the move
            split = pieces(inside, VANISHED_FRAMES, player_x)
            if split and segment[1] - split[-1][-1][0] <= VANISHED_FRAMES:
                split = split[:-1]
            for piece in split:
                if piece[-1][0] - piece[0][0] < MIN_PIECE_FRAMES:
                    continue                # a respawn drop cut short by the jump to the new life's x
                tail = ending(piece)
                if tail:
                    patterns = tuple(run[0] for run in tail)
                    if patterns not in endings:
                        endings[patterns] = Animation("move", patterns, tuple(run[1] for run in tail), 0,
                                                      tuple((run[2], items[run[2]]) for run in tail), f"{move}_end")
                    endings[patterns].count += 1
        result += sorted(endings.values(), key=lambda animation: -animation.count)
    return result


def feet_line(samples: list[tuple[Item, int]]) -> tuple[int, int] | None:
    """(offset, sign) with the bottom of the player's box ~ offset + sign * RAM y, from (item, y) samples of frames
    where the player is surely recognised; None when neither sign fits (a y that is not the feet's height)."""
    if len(samples) < FEET_MIN_SAMPLES:
        return None
    best = None
    for sign in (1, -1):
        offsets = sorted(item.y + item.h - sign * y for item, y in samples)
        offset = offsets[len(offsets) // 2]
        spreads = sorted(abs(value - offset) for value in offsets)
        # the sign from a high percentile (the y barely moves but in jumps, and the jumps decide it); the line is
        # kept when most samples sit on it (some may be a marker taken for the player)
        key = (spreads[len(spreads) * 95 // 100], spreads[len(spreads) * 3 // 4])
        if best is None or key < best[2]:
            best = (offset, sign, key)
    return (best[0], best[1]) if best[2][1] <= FEET_TOLERANCE // 2 else None


def jumped(player_x: dict[int, int] | None, before: int, after: int) -> bool:
    """The player's RAM x jumps by TELEPORT_X or more somewhere between frames `before` and `after`."""
    if not player_x:
        return False
    for index in range(before, after):
        x, following = player_x.get(index), player_x.get(index + 1)
        if x is not None and following is not None and abs(following - x) >= TELEPORT_X:
            return True
    return False


def pieces(track: list[tuple[int, Item]], gap: int,
           player_x: dict[int, int] | None = None) -> list[list[tuple[int, Item]]]:
    """A track split where `gap` or more frames are missing or, with the player's RAM x, where it jumps by
    TELEPORT_X or more between the two frames (a game that puts the next life back at once, as Metal Slug with two
    players)."""
    result: list[list[tuple[int, Item]]] = []
    for index, item in track:
        if not result or index - result[-1][-1][0] > gap or jumped(player_x, result[-1][-1][0], index):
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
