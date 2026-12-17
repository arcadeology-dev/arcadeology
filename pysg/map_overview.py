"""One picture of a zone with all its layers (see `maps`).

Where the layers scroll at different speeds no picture can be exact: a distant background is either repeated or cut.
Every line of the overview therefore comes from a moment of the game, and the moment changes where it shows least:
where the background is plain, or hidden by the layer in front. Between two changes the layers stay as the player saw
them, so a thing in the background is drawn once and whole. Long stretches that repeat are then shortened and the
empty borders removed: the pictures of the single layers keep the exact geometry."""
from __future__ import annotations

from collections import Counter

import numpy as np

from .maps import MIN_SAMPLES, Zone

STEP = 8                    # pixels: the moment can change every so many lines
MAX_MOMENTS = 96            # moments compared for a line
CUT = 2.0                   # cost of a change, in lines full of detail...
APPEAR = 64                 # ...and lines of detail that a layer appearing or disappearing counts for
SEAM = 100.0                # weight of the difference in brightness between the two sides of a change
MAX_DRIFT = 0.75            # part of the screen the map may move sideways and still be a strip
EMPTY_BORDER = 0.1          # a border line that draws less than this part of its length is a leftover
REPEAT_SAME = 0.9            # part of the pixels of a line that must be equal in a repeated stretch


def _is_strip(zone: Zone, width: int, height: int) -> int | None:
    """Axis along which the zone scrolls (0 = x, 1 = y), None if it goes both ways."""
    xs, ys = (np.ptp(np.array(one)) for one in zip(*zone.main.places.values()))
    axis = 0 if xs >= ys else 1
    return axis if (ys / height if axis == 0 else xs / width) <= MAX_DRIFT else None


def _detail(picture: np.ndarray) -> np.ndarray:
    """Part of the pixels of each line that differ from the one before, along the line or across."""
    changed = np.zeros(picture.shape, bool)
    changed[:, 1:] = picture[:, 1:] != picture[:, :-1]
    changed[1:] |= picture[1:] != picture[:-1]
    return changed.mean(axis=1)


def _tones(picture: np.ndarray, parts: int = 16) -> np.ndarray:
    """Brightness (0-1) of each line in `parts` stretches: what the eye compares at a seam."""
    channels = picture.view(np.uint8).reshape(*picture.shape, 4)[..., :3].mean(axis=2, dtype=np.float32) / 255
    return np.stack([part.mean(axis=1) for part in np.array_split(channels, parts, axis=1)], axis=1)


def _seen_only(picture: np.ndarray, crop: list) -> np.ndarray:
    """Without the edge of the tiles that were only partly on screen: the game may keep other things there."""
    picture = np.array(picture, order="C")
    picture[:, :max(crop[0], 0)] = 0
    picture[:, max(crop[1], 0):] = 0
    return picture


def _moments(zone: Zone, pieces: list, axis: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(position along the strip, offset of each piece along and across it, which pieces are there) of the different
    moments. A point p of the main map is the point p + offset of the piece's."""
    known: dict = {}
    for frame, place in sorted(zone.main.places.items()):
        offsets = tuple((piece.places[frame][axis] - place[axis], piece.places[frame][1 - axis] - place[1 - axis])
                        if frame in piece.places else None for piece in pieces)
        known.setdefault((place[axis], offsets), None)
    at = np.array([place for place, _ in known])
    there = np.array([[one is not None for one in offsets] for _, offsets in known], bool).reshape(len(at), len(pieces))
    moves = np.array([[one or (0, 0) for one in offsets] for _, offsets in known], int).reshape(len(at), len(pieces), 2)
    return at, moves, there


def _choose(lines: np.ndarray, length: int, at, moves, there, starts, details, tones, visible) -> np.ndarray:
    """The moment of each line of `lines` (shortest path: the cost is the detail repeated or skipped at each change).
    `starts`, `details`, `tones`: first line, detail and brightness of each piece; `visible`: {piece: part of each line that it can show}."""
    sums = [np.concatenate([[0.0], np.cumsum(detail)]) for detail in details]

    def total(piece: int, where):
        return sums[piece][np.clip(where - starts[piece], 0, len(sums[piece]) - 1)]

    def tone(piece: int, where):
        return tones[piece][np.clip(where - starts[piece], 0, len(tones[piece]) - 1)]

    costs, backs, groups = None, [], []
    for number, line in enumerate(lines):
        valid = np.flatnonzero((at <= line) & (line < at + length))
        if not len(valid):
            valid = np.array([np.argmin(np.minimum(abs(at - line), abs(at + length - line)))])
        if len(valid) > MAX_MOMENTS:
            valid = valid[np.linspace(0, len(valid) - 1, MAX_MOMENTS).astype(int)]
        if costs is None:
            costs = np.zeros(len(valid))
        else:
            before = groups[-1]
            change = np.full((len(before), len(valid)), CUT)
            for piece in range(len(starts)):
                a, b = line + moves[before, piece, 0], line + moves[valid, piece, 0]
                near_a = (total(piece, a + APPEAR) - total(piece, a - APPEAR)) / 2
                near_b = (total(piece, b + APPEAR) - total(piece, b - APPEAR)) / 2
                both = there[before, piece][:, None] & there[valid, piece][None]
                lost = abs(total(piece, b)[None] - total(piece, a)[:, None])
                aside = abs(moves[before, piece, 1][:, None] - moves[valid, piece, 1][None])
                lost = lost + SEAM * abs(tone(piece, a)[:, None] - tone(piece, b)[None]).mean(axis=2)
                lost = lost + np.minimum(aside, APPEAR) / APPEAR * near_a[:, None]
                alone = (near_a * there[before, piece])[:, None] + (near_b * there[valid, piece])[None]
                change += np.where(both, lost, alone) * visible[piece][number]
            change[before[:, None] == valid[None]] = 0
            whole = costs[:, None] + change
            backs.append(whole.argmin(axis=0))
            costs = whole.min(axis=0)
        groups.append(valid)
    chosen = int(costs.argmin())
    result = [groups[-1][chosen]]
    for valid, back in zip(groups[-2::-1], backs[::-1]):
        chosen = int(back[chosen])
        result.append(valid[chosen])
    return np.array(result[::-1])


def _paste(out: np.ndarray, picture: np.ndarray, top: int, left: int) -> None:
    """Draws the opaque pixels of `picture` with its corner at (top, left), which may be outside."""
    y0, x0 = max(top, 0), max(left, 0)
    y1, x1 = min(top + picture.shape[0], out.shape[0]), min(left + picture.shape[1], out.shape[1])
    if y0 < y1 and x0 < x1:
        part = picture[y0 - top:y1 - top, x0 - left:x1 - left]
        np.copyto(out[y0:y1, x0:x1], part, where=part != 0)


def trim(picture: np.ndarray) -> list[int]:
    """[top, bottom, left, right] without the borders where nothing, or only a fragment, is drawn."""
    box = [0, picture.shape[0], 0, picture.shape[1]]
    for axis in (0, 1):
        drawn = np.flatnonzero((picture[box[0]:box[1], box[2]:box[3]] != 0).mean(axis=1 - axis) >= EMPTY_BORDER)
        if drawn.size:
            box[2 * axis:2 * axis + 2] = int(drawn[0]), int(drawn[-1]) + 1
    return box


def shorten(picture: np.ndarray, screen: int) -> list[list[int]]:
    """[[first, after the last]] lines to keep: a stretch that repeats keeps whole periods for at least a screen."""
    numbers: dict = {}
    ids = np.array([numbers.setdefault(line.tobytes(), len(numbers)) for line in np.ascontiguousarray(picture)])
    blank = numbers.get(bytes(picture.shape[1] * picture.itemsize), -1)
    kept = np.arange(len(picture))
    start = 0
    while start + 2 * screen < len(picture):
        runs = [(_run(picture, start, period, screen), period) for period in _periods(ids, start, screen, blank)]
        run, period = max(runs, default=(0, 0))
        if run < screen:
            start += STEP
            continue
        keep = -(-screen // period) * period
        cut = (run + period - keep) // period * period
        if cut >= screen:
            picture, ids, kept = (np.concatenate([one[:start], one[start + cut:]]) for one in (picture, ids, kept))
            start += keep
        else:
            start += run
    edges = np.flatnonzero(np.diff(kept) != 1) + 1
    return [[int(part[0]), int(part[-1]) + 1] for part in np.split(kept, edges) if len(part)]


def _run(picture: np.ndarray, start: int, period: int, screen: int) -> int:
    """How many lines from `start` are the same as those `period` further on."""
    run = 0
    while start + run + period < len(picture):
        b = picture[start + run + period:start + run + period + screen]
        a = picture[start + run:start + run + len(b)]
        same = (a == b).mean(axis=1) >= REPEAT_SAME
        if not same.all():
            return run + int(same.argmin())
        run += len(b)
    return run


def _periods(ids: np.ndarray, start: int, screen: int, blank: int) -> list[int]:
    """Distances at which the lines of the screen at `start` come back, the most common ones."""
    votes: Counter = Counter()
    for line in range(start, start + screen, max(1, screen // 16)):
        if ids[line] != blank:
            votes.update((np.flatnonzero(ids[line + 1:] == ids[line])[:64] + 1).tolist())
    return [period for period, count in votes.most_common(6) if count >= 4]


def compose(recipe: dict, pictures: list, shown=None) -> np.ndarray:
    """(h, w) ARGB of a recipe of `overview`, 0 where nothing is drawn. `pictures`: one per piece of the recipe, None
    if it is not in `shown` (numbers of the pieces to draw, None = all, over the backdrop if the recipe has one)."""
    axis, pieces = recipe["axis"], recipe["pieces"]
    layers = {number: _seen_only(pictures[number].T if axis == 0 else pictures[number], piece["crop"])
              for number, piece in enumerate(pieces) if shown is None or number in shown}
    out = np.zeros(recipe["size"], np.uint32)
    for first, last, offsets in recipe["stretches"]:
        part = out[first:last]
        for number, piece in enumerate(pieces):                     # from the farthest
            if number in layers and offsets[number] is not None:
                _paste(part, layers[number], offsets[number][0] - first, offsets[number][1])
    if "box" in recipe:
        top, bottom, left, right = recipe["box"]
        out = out[top:bottom, left:right]
        out = np.concatenate([out[first:last] for first, last in recipe["keep"]])
    if shown is None and recipe.get("backdrop"):
        out[out == 0] = recipe["backdrop"]
    return out.T if axis == 0 else out


def overview(zone: Zone, width: int, height: int, draw, backdrop: int = 0) -> tuple[np.ndarray, dict, list] | None:
    """(picture: (h, w) ARGB, 0 where nothing is drawn; recipe to make it again with some layers only, plain lists; the
    pieces of the recipe); None if the zone scrolls both ways. `draw(piece)`: its picture. `backdrop`: ARGB shown
    where no layer draws, 0 = leave it empty."""
    axis = _is_strip(zone, width, height)
    if axis is None:
        return None
    main = zone.main
    length, across = (width, height) if axis == 0 else (height, width)
    pieces = [piece for piece in zone.seen if len(piece.places.keys() & main.places.keys()) >= MIN_SAMPLES]

    def crop(piece) -> list:
        sides = [place[1 - axis] - piece.bounds[1 - axis] for place in piece.places.values()]
        return [int(min(sides)), int(max(sides)) + across]

    raw = {id(piece): draw(piece) for piece in (*pieces, main)}
    crops = {id(piece): crop(piece) for piece in (*pieces, main)}
    pictures = [_seen_only(raw[id(piece)].T if axis == 0 else raw[id(piece)], crops[id(piece)])
                for piece in (*pieces, main)]
    front = pictures.pop()
    starts = [piece.bounds[axis] for piece in pieces]
    top, side = main.bounds[axis], main.bounds[1 - axis]
    at, moves, there = _moments(zone, pieces, axis)
    first, last = int(at.min()), int(at.max()) + length
    lines = np.arange(first, last, STEP)
    hidden = (front != 0).mean(axis=1)
    open_lines = 1 - hidden[np.clip(lines - top, 0, len(hidden) - 1)]
    visible = [np.ones(len(lines)) if piece.depth > main.depth else open_lines for piece in pieces]
    chosen = _choose(lines, length, at, moves, there, starts, [_detail(one) for one in pictures],
                     [_tones(one) for one in pictures], visible)

    order = sorted([(piece.depth, number) for number, piece in enumerate(pieces)] + [(main.depth, -1)])
    edges = [0, *(np.flatnonzero(np.diff(chosen)) + 1).tolist(), len(lines)]
    stretches = []
    for a, b in zip(edges, edges[1:]):
        offsets: list = []                                  # corner of each piece in the picture: along, across
        for _, number in order:
            if number < 0:
                offsets.append([top - first, 0])
            elif there[chosen[a], number]:
                along, aside = moves[chosen[a], number].tolist()
                offsets.append([starts[number] - along - first, pieces[number].bounds[1 - axis] - aside - side])
            else:
                offsets.append(None)
        stretches.append([a * STEP, min(b * STEP, last - first), offsets])
    ordered = [main if number < 0 else pieces[number] for _, number in order]
    recipe = {"axis": axis, "size": [last - first, front.shape[1]], "stretches": stretches,
              "pieces": [{"layer": piece.layer, "main": piece is main, "crop": crops[id(piece)]} for piece in ordered]}
    parts = [raw[id(piece)] for piece in ordered]
    whole = compose(recipe, parts)
    whole = whole.T if axis == 0 else whole
    box = trim(whole)
    recipe["box"] = box
    recipe["keep"] = shorten(whole[box[0]:box[1], box[2]:box[3]], length)
    if backdrop:
        recipe["backdrop"] = backdrop
    return compose(recipe, parts), recipe, ordered
