"""Maps of the levels: the background layers of the sessions put together along the scroll positions of the game.

A layer is a window on a tile map in video memory: the registers say where the window is, the game rewrites the tiles
outside it while the level scrolls. Every sample gives the tiles on screen and their place; samples whose common tiles
agree belong to the same piece of map, anything else (another room, a title) starts a new one. Pieces that show the
same place in two moments or two sessions are joined.

Layers scroll at different speeds (parallax): each one has its own picture, exact. What the player saw is one picture
only where the layers move together; elsewhere it can only be a mosaic, where a distant background repeats.

Nothing here knows the hardware: see `cps_maps` for the samples of a family."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

SAME_PLACE = 0.6            # part of the drawn tiles common to a sample and the map that must agree
MIN_COMMON = 8              # drawn tiles in common needed to tell
MIN_SAMPLES = 3             # a piece seen in fewer samples is a change of scene caught in the middle
MIN_TRAVEL = 96             # pixels a zone must scroll: titles, menus and other fixed screens are not maps
LONG_STAY = 1800            # frames of one session: a fixed screen shown this long is a place of the game (a boss, a fight), not a title
JOIN_AGREEMENT = 0.85       # two pieces are the same place: part of the common tiles that agree...
JOIN_COMMON = 60            # ...how many of them...
JOIN_DISTINCT = 20          # ...and how many different ones (a plain sky or a repeated wall says nothing)
JOIN_CLEAR = 1.2            # ...and how much better than the next best place
INSIDE = 0.95               # part of a piece that lies on the other one, agreeing: nothing new, any place is good...
INSIDE_DISTINCT = 8         # ...with at least these different tiles: a short stretch of road repeats few of them
INSIDE_PLACES = 256         # places tried for it
OVERLAY_COVER = 0.4         # a still layer in front that draws less than this part of the screen: scores, not scenery
MAIN_COVER = 0.25           # the main layer draws at least this part of its map
BEHIND = 0.5                # part of its time a piece must be seen with the main layers of other zones to go with them
FADE = 0.97                 # part of the colours that must all be darker, or all lighter, in a fade or a flash


@dataclass(frozen=True)
class LayerSample:
    """What a layer shows in a frame. `frame`: (session number, frame index). `x`, `y`: position of the top left corner
    of the screen on the window's map, pixels. `cells`: {(column, row) on that map: tile}; a tile is any hashable
    value that identifies its picture, None if nothing is drawn. `palette`: the layer's colours, bytes of uint32 ARGB."""
    frame: tuple
    x: int
    y: int
    cells: dict
    palette: bytes
    depth: int = 0              # drawing order: 0 = the farthest
    period: tuple | None = None # (width, height) in pixels of the window's map, where its size is not fixed


@dataclass
class MapPiece:
    """A piece of map of a layer."""
    layer: int
    tile_size: int
    cells: dict = field(default_factory=dict)       # (column, row) -> Counter of tiles
    palettes: dict = field(default_factory=dict)    # (column, row) -> Counter of palettes
    places: dict = field(default_factory=dict)      # frame -> (x, y) of the screen on the map
    palette_counts: Counter = field(default_factory=Counter)
    depths: Counter = field(default_factory=Counter)

    def agreement(self, cells: dict) -> tuple[int, int, int]:
        """(drawn tiles that agree, drawn tiles in common, places in common)."""
        same = drawn = common = 0
        for place, tile in cells.items():
            seen = self.cells.get(place)
            if seen is None:
                continue
            common += 1
            if tile is not None or None not in seen:
                drawn += 1
                same += tile in seen
        return same, drawn, common

    def add(self, frame: tuple, x: int, y: int, cells: dict, palette: bytes, depth: int = 0) -> None:
        self.places[frame] = (x, y)
        self.depths[depth] += 1
        self.palette_counts[palette] += 1
        for place, tile in cells.items():
            self.cells.setdefault(place, Counter())[tile] += 1
            self.palettes.setdefault(place, Counter())[palette] += 1

    def join(self, other: "MapPiece", dx: int, dy: int) -> None:
        """Takes in `other`, whose map is moved by (dx, dy) tiles."""
        for (column, row), tiles in other.cells.items():
            self.cells.setdefault((column + dx, row + dy), Counter()).update(tiles)
            self.palettes.setdefault((column + dx, row + dy), Counter()).update(other.palettes[column, row])
        for frame, (x, y) in other.places.items():
            self.places[frame] = (x + dx * self.tile_size, y + dy * self.tile_size)
        self.palette_counts.update(other.palette_counts)
        self.depths.update(other.depths)

    def main_tiles(self) -> dict:
        return {place: tiles.most_common(1)[0][0] for place, tiles in self.cells.items()}

    @property
    def drawn_area(self) -> int:
        return sum(tile is not None for tile in self.main_tiles().values()) * self.tile_size ** 2

    @property
    def steadiness(self) -> float:
        """Part of the tiles seen, over all the screens, that are the ones of the map: 1 = every screen fits."""
        return (sum(tiles.most_common(1)[0][1] for tiles in self.cells.values())
                / sum(tiles.total() for tiles in self.cells.values()))

    @property
    def cover(self) -> float:
        """Part of the map seen that is drawn."""
        return self.drawn_area / (len(self.cells) * self.tile_size ** 2)

    @property
    def depth(self) -> int:
        return self.depths.most_common(1)[0][0]

    @property
    def travel(self) -> int:
        """The longer side of the range of the scroll positions."""
        xs, ys = zip(*self.places.values())
        return max(max(xs) - min(xs), max(ys) - min(ys))

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        """Pixels (left, top, right, bottom) of the tiles seen."""
        columns, rows = zip(*self.cells)
        size = self.tile_size
        return min(columns) * size, min(rows) * size, (max(columns) + 1) * size, (max(rows) + 1) * size

    @property
    def main_palette(self):
        return self.palette_counts.most_common(1)[0][0]

    def colours(self) -> dict:
        """{palette: palette to draw with}: the main one for its fades and flashes."""
        main = self.main_palette
        return {palette: main if is_fade(palette, main) else palette for palette in self.palette_counts}

    def picture(self) -> dict:
        """{place: (tile, palette)} to draw: the most seen tile, in the piece's main colours if the place was ever seen
        with them (or with a fade of them), so that colour cycles do not make a patchwork."""
        main, colours, result = self.main_palette, self.colours(), {}
        for place, tile in self.main_tiles().items():
            if tile is not None:
                seen: Counter = Counter()
                for palette, count in self.palettes[place].items():
                    seen[colours[palette]] += count
                result[place] = tile, main if main in seen else seen.most_common(1)[0][0]
        return result


def is_fade(palette: bytes, main: bytes) -> bool:
    """`palette` is `main` on its way to or from black, white or a colour: each of red, green and blue is lower (or
    higher) everywhere. New colours loaded for another place go both ways."""
    if palette == main:
        return True
    a, b = (np.frombuffer(one, np.uint32) for one in (palette, main))
    if ((a != 0) & (b == 0)).any():         # colours that `main` does not have (0 = not used there)
        return False
    changed = (a != b) & (a != 0)
    if not changed.any():
        return True
    for shift in (16, 8, 0):
        x, y = (one[changed] >> shift & 0xFF for one in (a, b))
        if max(np.mean(x <= y), np.mean(x >= y)) < FADE:
            return False
    return True


def wrapped_step(before: int, after: int, period: int) -> int:
    """Shortest way from a scroll position to the next on a map that repeats every `period` pixels."""
    return (after - before + period // 2) % period - period // 2


def build_pieces(samples, layer: int, tile_size: int, period: int) -> list[MapPiece]:
    """The pieces of map of a layer in one session. `period`: side in pixels of the tile map in video memory, where the
    window wraps."""
    pieces: list[MapPiece] = []
    piece: MapPiece | None = None
    before: LayerSample | None = None
    x = y = 0
    for sample in samples:
        if before is None:
            x, y = sample.x, sample.y
        else:
            wide, high = sample.period or (period, period)
            x += wrapped_step(before.x, sample.x, wide)
            y += wrapped_step(before.y, sample.y, high)
        before = sample
        dx, dy = (x - sample.x) // tile_size, (y - sample.y) // tile_size
        cells = {(column + dx, row + dy): tile for (column, row), tile in sample.cells.items()}
        if piece is not None:
            same, drawn, common = piece.agreement(cells)
            if not common or drawn >= MIN_COMMON and same < SAME_PLACE * drawn:
                piece = None
        if piece is None:
            piece = MapPiece(layer, tile_size)
            pieces.append(piece)
        piece.add(sample.frame, x, y, cells, sample.palette, sample.depth)
    return [piece for piece in pieces if len(piece.places) >= MIN_SAMPLES]


def find_place(piece: MapPiece, other: MapPiece) -> tuple[int, int] | None:
    """Where `other` lies on the map of `piece` (tiles), None if it is another place or it is not certain."""
    tiles, others = piece.main_tiles(), other.main_tiles()
    where: dict = {}
    for place, tile in tiles.items():
        if tile is not None:
            where.setdefault(tile, []).append(place)
    votes: Counter = Counter()
    for (column, row), tile in others.items():
        found = where.get(tile, ()) if tile is not None else ()
        if 0 < len(found) <= 16:                        # a tile used everywhere does not tell the place
            for c, r in found:
                votes[c - column, r - row] += 1

    def score(dx: int, dy: int) -> tuple:
        pairs = [(tiles[column + dx, row + dy], tile) for (column, row), tile in others.items()
                 if (column + dx, row + dy) in tiles]
        drawn = [(a, b) for a, b in pairs if a is not None or b is not None]
        same = [a for a, b in drawn if a == b]
        return len(same), len(drawn), len(set(same)), dx, dy

    scores = sorted((score(*place) for place, _ in votes.most_common(8)), reverse=True)
    size = min(sum(tile is not None for tile in one.values()) for one in (tiles, others))
    for one in scores or (score(*place) for place in _repeated_places(where, others)):
        if one[0] >= max(INSIDE * size, INSIDE * one[1], JOIN_COMMON) and one[2] >= INSIDE_DISTINCT:
            return one[3:]
    if not scores:
        return None
    same, drawn, distinct, dx, dy = scores[0]
    if same < JOIN_COMMON or distinct < JOIN_DISTINCT or same < JOIN_AGREEMENT * drawn:
        return None
    if len(scores) > 1 and scores[1][0] * JOIN_CLEAR > same:
        return None
    return dx, dy


def _repeated_places(where: dict, others: dict) -> list[tuple[int, int]]:
    """Places to try for a piece made only of tiles that come back all the time: those of its rarest tile."""
    drawn = {tile for tile in others.values() if tile is not None}
    if not drawn or len(drawn & where.keys()) < INSIDE * min(len(drawn), len(where)):
        return []
    tile = min(drawn & where.keys(), key=lambda one: (len(where[one]), str(one)))
    column, row = min(place for place, one in others.items() if one == tile)
    mine = [(c - column, r - row) for c, r in where[tile]]
    # the larger piece may be either one: also this piece's first tile under each of the others
    first = min(where[tile])
    mine += [(first[0] - c, first[1] - r) for (c, r), one in others.items() if one == tile]
    return sorted(set(mine), key=lambda place: (abs(place[0]) + abs(place[1]), place))[:INSIDE_PLACES]


def join_pieces(pieces: list[MapPiece]) -> list[MapPiece]:
    """Pieces of the same layer that show the same place become one (a level played twice, two sessions)."""
    kept: list[MapPiece] = []
    for piece in pieces:
        while True:
            for other in kept:
                place = find_place(other, piece) if other.layer == piece.layer else None
                if place is not None:
                    kept.remove(other)
                    other.join(piece, *place)
                    piece = other                       # larger now: it may touch another one
                    break
            else:
                kept.append(piece)
                break
    return sorted(kept, key=lambda one: min(one.places))


def overlays(pieces: list[MapPiece]) -> set[int]:
    """ids of the pieces that are scores, lives and messages: a layer in front that draws on a small part of the screen
    and never moves while another one scrolls behind it. A message may last too little to tell: what holds for one
    piece of a layer holds for its other still pieces."""
    still = [piece for piece in pieces if piece.cover < OVERLAY_COVER and piece.travel == 0]
    layers = set()
    for piece in still:
        for other in pieces:
            if other.layer != piece.layer and other.depth < piece.depth:
                seen = {other.places[frame] for frame in piece.places if frame in other.places}
                if len(seen) > 1:
                    layers.add(piece.layer)
    return {id(piece) for piece in still if piece.layer in layers}


@dataclass
class Zone:
    """A stretch of a level: the main layer, where the player walks, and the pieces of the others seen with it."""
    main: MapPiece
    others: list = field(default_factory=list)
    seen: list = field(default_factory=list)    # every piece on screen with the main one, also those of other zones

    @property
    def pieces(self) -> list[MapPiece]:
        return [self.main, *self.others]

    def parallax(self) -> bool:
        """The layers do not move together: no single picture can show them all."""
        for piece in self.seen:
            shifts = {(x - self.main.places[frame][0], y - self.main.places[frame][1])
                      for frame, (x, y) in piece.places.items() if frame in self.main.places}
            if len(shifts) > 1:
                return True
        return False


def _together(a: MapPiece, b: MapPiece) -> int:
    return len(a.places.keys() & b.places.keys())


def build_zones(pieces: list[MapPiece], interval: int = 1) -> tuple[list[Zone], int]:
    """(zones in order of appearance, how many fixed screens were left out). The main layer is the one in front, as long
    as it draws enough; the pieces behind go to the zone they were seen with for the longest time. `interval`: frames from a sample to the next."""
    drawn = [piece for piece in pieces if piece.drawn_area]
    scores = overlays(drawn)
    drawn = [piece for piece in drawn if id(piece) not in scores]
    zones: list[Zone] = []
    for piece in sorted(drawn, key=lambda one: (one.cover < MAIN_COVER, -one.depth, -one.drawn_area)):
        # a text that crosses the screen for a moment is in front of a whole level, but the level is not its background
        behind = [(_together(piece, zone.main), -number) for number, zone in enumerate(zones)
                  if zone.main.layer != piece.layer]
        if sum(count for count, _ in behind) >= BEHIND * len(piece.places):
            zones[-max(behind)[1]].others.append(piece)
        else:
            zones.append(Zone(piece))
    for zone in zones:
        zone.seen = [piece for piece in drawn
                     if piece.layer != zone.main.layer and _together(piece, zone.main)]
    # a logo that slides in front of a still picture does not make a map
    moving = [zone for zone in zones
              if max(piece.travel for piece in zone.pieces if piece.depth <= zone.main.depth) >= MIN_TRAVEL
              or max(Counter(number for number, _ in zone.main.places).values()) * interval >= LONG_STAY]
    kept = {id(piece) for zone in moving for piece in zone.pieces}
    for zone in moving:
        zone.seen = [piece for piece in zone.seen if id(piece) in kept]     # not the titles that cross a level
    return sorted(moving, key=lambda zone: min(zone.main.places)), len(zones) - len(moving)


def on_map(x: int, y: int, width: int, height: int, shape: tuple) -> tuple[tuple, tuple]:
    """(area of the map, area of the screen) where a screen at (x, y) lies on a map of `shape`: the tiles cut by the
    edge of the screen may not be on it."""
    left, top = max(0, x), max(0, y)
    right, bottom = max(left, min(x + width, shape[1])), max(top, min(y + height, shape[0]))
    return np.s_[top:bottom, left:right], np.s_[top - y:bottom - y, left - x:right - x]


def mosaic(zone: Zone, width: int, height: int, screen, hidden=lambda frame: None, backdrop: int = 0) -> np.ndarray:
    """What the player saw, on the map of the main layer: each point from the screen where it was nearest to the
    centre. `screen(frame, {layer: {palette: palette to use}})`: (h, w) ARGB of some layers, 0 where nothing is drawn.
    `hidden(frame)`: mask of the screen where the layers cannot be seen, or None. `backdrop`: ARGB shown where no layer
    draws, 0 = leave it empty."""
    main = zone.main
    left, top, right, bottom = main.bounds
    colours = {main.layer: main.colours()}
    for piece in zone.seen:
        colours.setdefault(piece.layer, {}).update(piece.colours())
    result = np.zeros((bottom - top, right - left), np.uint32)
    nearest = np.full(result.shape, np.inf, np.float32)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    distance = abs(xs - (width - 1) / 2) / width + abs(ys - (height - 1) / 2) / height
    chosen: dict = {}
    for frame, place in sorted(main.places.items()):    # the first time at each place
        chosen.setdefault(place, frame)
    for (x, y), frame in chosen.items():
        area, seen = on_map(x - left, y - top, width, height, result.shape)
        better = distance[seen] < nearest[area]
        covered = hidden(frame)
        if covered is not None:
            better &= ~covered[seen]
        if better.any():
            nearest[area][better] = distance[seen][better]
            result[area][better] = screen(frame, colours)[seen][better]
    if backdrop:
        result[(result == 0) & np.isfinite(nearest)] = backdrop
    return result


def match(piece: MapPiece, picture: np.ndarray, real, hidden=lambda frame: None, frames: int = 40) -> float | None:
    """Part of the drawn pixels of the real layer that the map reproduces exactly, over some of its screens spread in
    time, fades in full colour. `real(frame, {layer: {palette: palette to use}})`: (h, w) ARGB, 0 = nothing drawn.
    `hidden`: as for `mosaic`."""
    left, top, _, _ = piece.bounds
    places = sorted(piece.places.items())
    colours = {piece.layer: piece.colours()}
    same = total = 0
    for number in np.unique(np.linspace(0, len(places) - 1, frames).round().astype(int)):
        frame, (x, y) = places[number]
        layer = real(frame, colours)
        area, seen = on_map(x - left, y - top, layer.shape[1], layer.shape[0], picture.shape)
        part, layer = picture[area], layer[seen]
        drawn = (layer != 0) | (part != 0)
        covered = hidden(frame)
        if covered is not None:
            drawn &= ~covered[seen]
        same += int((layer == part)[drawn].sum())
        total += int(drawn.sum())
    return same / total if total else None


def collect(source, frames: list, progress=lambda: None) -> dict:
    """{layer: samples} of every frame of a family's source (`cps_maps.CpsLayers`)."""
    samples: dict = {}
    for frame in frames:
        for layer, sample in source.samples(frame).items():
            samples.setdefault(layer, []).append(sample)
        progress()
    return samples


def find_zones(samples: dict, tile_sizes: dict, periods: dict) -> tuple[list[Zone], int]:
    """(zones, fixed screens left out) of all the sessions."""
    pieces = []
    for layer, own in sorted(samples.items()):
        by_session: dict = {}
        for sample in own:
            by_session.setdefault(sample.frame[0], []).append(sample)
        found = [piece for part in by_session.values()
                 for piece in build_pieces(part, layer, tile_sizes[layer], periods[layer])]
        pieces += join_pieces([piece for piece in found if piece.drawn_area])
    frames = sorted({sample.frame for own in samples.values() for sample in own})
    steps = [b[1] - a[1] for a, b in zip(frames, frames[1:]) if a[0] == b[0]]
    return build_zones(pieces, int(np.median(steps)) if steps else 1)
