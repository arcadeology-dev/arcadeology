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
- an action is a run of poses played once between the cycles of an entity and seen at least twice.

Durations are in frames (the game's own timing; Metal Slug updates its graphics at 30 fps: 2 frames at least).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np

MIN_OVERLAP = 0.3          # share of the smaller box two boxes of one entity overlap in consecutive frames
MAX_GAP = 4                # frames an object may be missing (blinking) and still continue its track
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
FEW_REPEATS = 3            # a cycle repeated fewer times (an action seen no more than MIN_ACTION_COUNT): to check
SIZE_JUMP = 2.0            # a pose this many times the area of the pose before (or after): maybe two objects joined

# Reasons for doubt attached to the animations found automatically (see `occurrence_flags`); the app shows them as
# labels and a proposal without any is "reliable". They flag the doubts that can be measured, not every error.
FLAG_FEW_REPEATS = "few_repeats"        # a cycle seen repeating only 2 times, an action seen only twice
FLAG_SEEN_ONCE = "seen_once"            # a one-shot animation seen once
FLAG_STRETCH_EDGE = "stretch_edge"      # begins with the first frame of the capture or ends with its last: maybe cut
FLAG_SCREEN_EDGE = "screen_edge"        # touches the edge of the screen: part of it may be hidden
FLAG_SIZE_JUMP = "size_jump"            # the size jumps between two poses: two objects joined, or one split
FLAG_FUSED = "fused"                    # a pose made of two or more big pieces apart: maybe two objects as one
FLAG_GAPS = "gaps"                      # frames missing between poses: blinking, or the object lost for a while
FLAG_PALETTE_CHANGE = "palette_change"  # the poses share no palette: maybe not the same object
FLAG_MERGED = "merged"                  # similar animations (mirrored, another first pose) counted as this one:
                                        # information, not a doubt
FLAGS = (FLAG_FUSED, FLAG_SIZE_JUMP, FLAG_PALETTE_CHANGE, FLAG_GAPS, FLAG_FEW_REPEATS, FLAG_SEEN_ONCE,
         FLAG_STRETCH_EDGE, FLAG_SCREEN_EDGE, FLAG_MERGED)
DOUBTS = tuple(flag for flag in FLAGS if flag != FLAG_MERGED)


def reliable(flags) -> bool:
    """No reason for doubt (FLAG_MERGED alone is information)."""
    return not any(flag in DOUBTS for flag in flags)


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
    kind: str              # "cycle" | "part_cycle" | "action" | "one_shot"
    patterns: tuple
    durations: tuple
    count: int = 1         # repetitions (cycles) or occurrences (one-shots)
    example: tuple = ()    # ((frame index, Item), ...) one occurrence of each pose, for rendering
    name: str = ""
    flags: set = field(default_factory=set)   # FLAG_* reasons for doubt; empty = reliable


def iter_tracks(frames: Iterable[tuple[int, list[Item]]]) -> Iterator[tuple[int, list[tuple[int, Item]]]]:
    """Tracks of entities, as (number, track), each as soon as it is closed (its entity missing for more than
    MAX_GAP frames), the rest at the end in number order: only the open tracks stay in memory, so a stretch of any
    length can be followed. Numbers count the tracks in the order they began. An item continues the track whose last
    item (in the previous frame, or up to MAX_GAP frames before: an object that blinks) shares a palette with it and
    overlaps it most (greedy, each item and each track at most once; the previous frame first)."""
    open_tracks: dict[int, list[tuple[int, Item]]] = {}   # number -> track, in number order
    count = 0
    for index, items in frames:
        for number in [number for number, track in open_tracks.items() if track[-1][0] < index - MAX_GAP - 1]:
            yield number, open_tracks.pop(number)
        recent = [(number, track) for number, track in open_tracks.items() if track[-1][0] < index]
        pairs = []
        for i, item in enumerate(items):
            for number, track in recent:
                last_index, before = track[-1]
                if item.palettes & before.palettes and similar_size(item, before):
                    overlap = item.overlap(before)
                    if overlap > MIN_OVERLAP:
                        pairs.append((index - last_index, -overlap, i, number))
        assigned, used = {}, set()
        for _, _, i, number in sorted(pairs):
            if i not in assigned and number not in used:
                used.add(number)
                assigned[i] = number
        for i, item in enumerate(items):
            number = assigned.get(i)
            if number is None:
                number, count = count, count + 1
                open_tracks[number] = []
            open_tracks[number].append((index, item))
    yield from open_tracks.items()


def track_entities(frames: Iterable[tuple[int, list[Item]]]) -> list[list[tuple[int, Item]]]:
    """All the tracks (see `iter_tracks`), in the order they began."""
    return [track for _, track in sorted(iter_tracks(frames), key=lambda pair: pair[0])]


def item_at(items: list[Item], x: int, y: int) -> Item | None:
    """The smallest item whose box holds the point (the character, not the vehicle around it)."""
    inside = [item for item in items if item.x <= x < item.x + item.w and item.y <= y < item.y + item.h]
    return min(inside, key=lambda item: item.w * item.h) if inside else None


def picked_track(frames: Iterable[tuple[int, list[Item]]], index: int, x: int, y: int) -> list[tuple[int, Item]]:
    """The track of the entity under (x, y) (screen pixels) on frame `index`; [] if nothing is there. Reads the
    frames only until that track is closed."""
    target: list[Item | None] = [None]

    def watched():
        for frame_index, items in frames:
            if frame_index == index:
                target[0] = item_at(items, x, y)
                if target[0] is None:
                    return
            yield frame_index, items

    for _, track in iter_tracks(watched()):
        if target[0] is not None and (index, target[0]) in track:
            return track
    return []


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
    The shortest period wins, so a pose may come back inside a cycle (breathing: 1 2 3 2). The duration of each
    pose is the one it has most often over the repetitions: the first or the last one may be cut (the capture began
    or the character changed move in the middle of a pose)."""
    seq = runs(sequence)
    patterns = [run[0] for run in seq]
    found = []
    for i, period, repetitions in cycle_spans(patterns):
        cycle = tuple(patterns[i:i + period])
        durations = tuple(
            Counter(seq[i + r * period + k][1] for r in range(repetitions)).most_common(1)[0][0]
            if repetitions > 2 or k not in (0, period - 1) else max(seq[i + k][1], seq[i + period + k][1])
            for k in range(period))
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
            if i + 2 * period > len(patterns):
                break                       # no room for two repetitions, nor for any longer period
            if patterns[i + period] != patterns[i]:
                continue                    # the second repetition does not even begin the same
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
    return actions_from_runs([run for run in runs(sequence) if end is None or run[2] < end], cycle_poses)


def actions_from_runs(seq: list[list[int]], cycle_poses: set | None = None) -> list[list[list[int]]]:
    """`actions` on the runs of a sequence (see `runs`), the poses of its final animation already left out."""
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
        if len(item.parts) * len(open_chains) > 16:     # many parts (a boss): the distances at once
            here = np.array([(dx, dy) for _, dx, dy in item.parts], np.int64)
            there = np.array([(cdx, cdy) for _, cdx, cdy in open_chains], np.int64)
            distance = np.abs(here[:, None, :] - there[None, :, :]).sum(axis=2)
            ps, ks = np.nonzero(distance <= PART_CHAIN_DISTANCE)
            near = distance[ps, ks]
            order = np.lexsort((ks, ps, near))
            options = [(int(near[o]), int(ps[o]), int(ks[o])) for o in order]
        else:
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


def occurrence_flags(boxes: list[Item], screen: tuple[int, int] | None, whole: bool = True, sizes: bool = True
                     ) -> set:
    """Reasons for doubt that one occurrence of an animation shows: `boxes` = the entity's box at each pose;
    `screen` (width, height) for the edge; `whole` = the animation of the whole entity (not of one of its parts);
    `sizes` = check the size between poses (not for explosions and debris, which grow and shrink by nature)."""
    flags = set()
    if screen and any(box.x <= 0 or box.y <= 0 or box.x + box.w >= screen[0] or box.y + box.h >= screen[1]
                      for box in boxes):
        flags.add(FLAG_SCREEN_EDGE)
    if whole and boxes:
        areas = [max(1, box.w * box.h) for box in boxes]
        if sizes and any(max(a, b) > SIZE_JUMP * min(a, b) for a, b in zip(areas, areas[1:])):
            flags.add(FLAG_SIZE_JUMP)
        if not frozenset.intersection(*[box.palettes for box in boxes]):
            flags.add(FLAG_PALETTE_CHANGE)
    return flags


def has_gaps(run_list: list[list[int]]) -> bool:
    """Frames missing between consecutive runs [pattern, frames, first, last]."""
    return any(run[2] != before[3] + 1 for before, run in zip(run_list, run_list[1:]))


def collect(frames: Iterable[tuple[int, list[Item]]], screen: tuple[int, int] | None = None
            ) -> dict[str, list[Animation]]:
    """Cycles of whole entities and of their parts, actions (played once between cycles) and one-shot animations
    (the last poses before an entity vanishes), over consecutive frames; each with its reasons for doubt (FLAG_*).
    `screen` (width, height): animations touching its edge are flagged.

    `frames` may be read one at a time (a generator): each track is analysed when it is closed and only what the
    actions need afterwards is kept (the runs of the sequences that have enough poses), so the memory does not grow
    with the length of the stretch. The result is the same as analysing the tracks in the order they began: the
    example of an animation comes from the earliest track that has it."""
    cycles: dict[tuple, Animation] = {}
    owners: dict[tuple, tuple] = {}                  # key -> (track number, order in the track) of its example
    durations: dict[tuple, Counter] = defaultdict(Counter)
    duration_owner: dict[tuple, tuple] = {}         # (key, durations) -> first owner, for ties
    endings: dict[tuple, Animation] = {}
    ending_owners: dict[tuple, int] = {}
    material: list[tuple] = []                       # (track number, end, [(runs, part)], items at run starts)
    first_index = last_index = None

    def counted(source):
        nonlocal first_index, last_index
        for index, items in source:
            if first_index is None:
                first_index = index
            last_index = index
            yield index, items

    def add(owner, kind, cycle, duration, repetitions, example, boxes):
        key = (kind, cycle)
        if key not in cycles or owner < owners[key]:
            count = cycles[key].count if key in cycles else 0
            cycles[key] = Animation(kind, cycle, duration, count, example,
                                    flags=occurrence_flags(boxes, screen, kind == "cycle"))
            owners[key] = owner
        cycles[key].count += repetitions
        durations[key][duration] += repetitions
        if (key, duration) not in duration_owner or owner < duration_owner[(key, duration)]:
            duration_owner[(key, duration)] = owner

    def analyse(number, track, last):
        items = dict(track)
        order = 0
        for cycle, duration, repetitions, starts in find_cycles([(index, item.pattern) for index, item in track]):
            add((number, order), "cycle", cycle, duration, repetitions,
                tuple((index, items[index]) for index in starts), [items[index] for index in starts])
            order += 1
        divided = len(track) >= MIN_TRACK_FRAMES and any(len(item.parts) > 1 for _, item in track)
        chains = part_chains(track) if divided else []
        for chain in chains:
            for cycle, duration, repetitions, starts in find_cycles(chain):
                example = tuple((index, Item(pattern, items[index].x, items[index].y, 0, 0, frozenset()))
                                for pattern, index in zip(cycle, starts))
                add((number, order), "part_cycle", cycle, duration, repetitions, example,
                    [items[index] for index in starts])
                order += 1
        tail = ending(track) if track[-1][0] < last - 1 else None
        if tail:
            patterns = tuple(run[0] for run in tail)
            if patterns not in endings or number < ending_owners[patterns]:
                count = endings[patterns].count if patterns in endings else 0
                flags = occurrence_flags([items[run[2]] for run in tail], screen, sizes=False)
                if tail[0][2] <= first_index:
                    flags.add(FLAG_STRETCH_EDGE)
                if has_gaps(tail):
                    flags.add(FLAG_GAPS)
                endings[patterns] = Animation("one_shot", patterns, tuple(run[1] for run in tail), count,
                                              tuple((run[2], items[run[2]]) for run in tail), flags=flags)
                ending_owners[patterns] = number
            endings[patterns].count += 1
        # what the actions need, once every cycle is known: the runs of each sequence (of the whole entity, or part
        # by part for an entity drawn in parts: each torso pose with each leg pose would make an action of nearly
        # every frame) that has enough distinct poses for an action, and the items where the runs begin
        end = tail[0][2] if tail else None
        sequences = [(chain, True) for chain in chains] if divided else \
            [([(index, item.pattern) for index, item in track], False)]
        kept = []
        for sequence, part in sequences:
            sequence_runs = [run for run in runs(sequence) if end is None or run[2] < end]
            if len({run[0] for run in sequence_runs}) >= MIN_ACTION:
                kept.append((sequence_runs, part))
        if kept:
            material.append((number, kept, {run[2]: items[run[2]] for sequence_runs, _ in kept
                                            for run in sequence_runs}))

    pending = []
    for number, track in iter_tracks(counted(frames)):
        if last_index is not None and track[-1][0] < last_index - MAX_GAP - 1:
            analyse(number, track, last_index)      # closed before the end: it ends before the last frame
        else:
            pending.append((number, track))
    for number, track in pending:
        analyse(number, track, last_index)
    if first_index is None:
        return {"cycles": [], "actions": [], "part_cycles": [], "one_shots": []}

    cycles = {key: cycles[key] for key in sorted(cycles, key=lambda key: owners[key])}
    endings = {key: endings[key] for key in sorted(endings, key=lambda key: ending_owners[key])}
    once: dict[tuple, Animation] = {}
    cycle_poses = {pattern for _, cycle in cycles for pattern in cycle}
    for number, kept, items in sorted(material, key=lambda entry: entry[0]):
        for sequence_runs, part in kept:
            for action in actions_from_runs(sequence_runs, cycle_poses):
                patterns = tuple(run[0] for run in action)
                if patterns in once:
                    once[patterns].count += 1
                    continue
                example = tuple((run[2], Item(run[0], items[run[2]].x, items[run[2]].y, 0, 0, frozenset())
                                 if part else items[run[2]]) for run in action)
                flags = occurrence_flags([items[run[2]] for run in action], screen, not part)
                if action[0][2] <= first_index or action[-1][3] >= last_index:
                    flags.add(FLAG_STRETCH_EDGE)
                once[patterns] = Animation("action", patterns, tuple(run[1] for run in action), 1, example,
                                           flags=flags)
    for key, animation in cycles.items():
        best = max(durations[key].values())
        animation.durations = min((duration for duration, count in durations[key].items() if count == best),
                                  key=lambda duration: duration_owner[(key, duration)])
        if animation.count < FEW_REPEATS:
            animation.flags.add(FLAG_FEW_REPEATS)
    for animation in once.values():
        if animation.count <= MIN_ACTION_COUNT:
            animation.flags.add(FLAG_FEW_REPEATS)
    for animation in endings.values():
        if animation.count == 1:
            animation.flags.add(FLAG_SEEN_ONCE)
    return {
        "cycles": sorted((a for a in cycles.values() if a.kind == "cycle"), key=_richness),
        "actions": sorted((a for a in once.values() if a.count >= MIN_ACTION_COUNT),
                          key=lambda a: (-a.count, -len(a.patterns))),
        "part_cycles": sorted((a for a in cycles.values() if a.kind == "part_cycle"), key=_richness),
        "one_shots": sorted(endings.values(), key=lambda a: (-a.count, -len(a.patterns))),
    }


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
    return near_duplicate_trimmed([trimmed(image) for image in a], [trimmed(image) for image in b], cycle)


def near_duplicate_trimmed(a: list[np.ndarray], b: list[np.ndarray], cycle: bool) -> bool:
    """`near_duplicate` on poses already trimmed (a mirrored trimmed pose is the trimmed mirrored pose)."""
    if len(a) != len(b) or not a:
        return False
    for side in (b, [image[:, ::-1] for image in b]):
        for shift in range(len(side) if cycle else 1):
            scores = [pose_match(x, y) for x, y in zip(a, side[shift:] + side[:shift])]
            if min(scores) >= NEAR_POSE and sum(scores) / len(scores) >= NEAR_MATCH:
                return True
    return False


FUSED_BLOCK = 4             # pixels: pieces closer than this count as touching
FUSED_SHARE = 0.2           # a "big" piece has at least this share of the pose's opaque pixels


def pieces_of(image: np.ndarray) -> list[int]:
    """Opaque pixels of each separate piece of an ARGB pose (pieces less than FUSED_BLOCK pixels apart are one),
    largest first."""
    opaque = (image >> 24) > 0
    h, w = opaque.shape
    rows, cols = -(-h // FUSED_BLOCK), -(-w // FUSED_BLOCK)
    padded = np.zeros((rows * FUSED_BLOCK, cols * FUSED_BLOCK), bool)
    padded[:h, :w] = opaque
    blocks = padded.reshape(rows, FUSED_BLOCK, cols, FUSED_BLOCK)
    weight = blocks.sum(axis=(1, 3))
    label = np.zeros((rows, cols), np.int32)
    sizes = []
    for start in zip(*np.nonzero(weight)):
        if label[start]:
            continue
        sizes.append(0)
        label[start] = len(sizes)
        stack = [start]
        while stack:
            r, c = stack.pop()
            sizes[-1] += int(weight[r, c])
            for nr in (r - 1, r, r + 1):
                for nc in (c - 1, c, c + 1):
                    if 0 <= nr < rows and 0 <= nc < cols and weight[nr, nc] and not label[nr, nc]:
                        label[nr, nc] = len(sizes)
                        stack.append((nr, nc))
    return sorted(sizes, reverse=True)


def fused(images: list[np.ndarray], share: float = 0.0) -> bool:
    """Two objects of one palette taken as one: more than `share` of the poses (0 = any pose) are made of two or
    more big pieces apart (FUSED_SHARE of the pixels each)."""
    count = 0
    for image in images:
        sizes = pieces_of(image)
        total = sum(sizes)
        if len(sizes) >= 2 and total and sizes[1] >= FUSED_SHARE * total:
            count += 1
    return bool(images) and count > share * len(images)


def too_small(images: list[np.ndarray]) -> bool:
    """Sparks and specks of debris: the largest pose (ARGB) has fewer than MIN_PIXELS opaque pixels."""
    return max((int(((image >> 24) > 0).sum()) for image in images), default=0) < MIN_PIXELS


def _richness(animation: Animation) -> tuple:
    """More distinct poses first (a walk before a two-pose flicker), then the most seen."""
    return -len(set(animation.patterns)), -animation.count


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
