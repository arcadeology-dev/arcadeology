"""The scenery of Neo Geo games for `maps`.

The Neo Geo has no scroll planes: a background is a row of sprites, one per 16-pixel column, and the game moves the
columns that leave the screen on one side to the other side. The range of sprites that a background goes round in
(32 columns in Metal Slug) is found where the row goes on from the last sprite of the range to the first one; each range
is a layer. The position on the map comes from the columns that a sample has in common with the one before."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from .boards import snk_neogeo as ng
from .maps import LayerSample
from .neogeo_sheets import MAX_SLOTS, STABLE_LAYER_SECONDS, empty_tile_mask

TILE = 16
EVERY = 10                  # frames between two samples, at least
RING = (20, 64)             # columns of a range
FIXED_RUN = 18              # columns of a row as wide as the screen: shorter ones are objects
MIN_COLUMNS = 4             # columns on screen that tell how a background moved
WIDE = 12                   # columns on screen at least once, or it is a vehicle or a door with sprites of a background
LINES = 512                 # height of the sprite space
BRIEF = 10                  # samples: what a layer shows for less is a vehicle, a blast or a change of scene
FIXTURE_COLUMNS = 3         # columns side by side of a piece of scenery with sprites of its own (the top of a cliff)...
FIXTURE_PLACES = 3          # ...seen at the same point of the map from at least these places of the screen
FAR = 1 << 20               # pixels between the places of two stretches that have nothing in common


@dataclass
class Strip:
    """The columns of a layer in a frame, on the same 16-pixel grid."""
    numbers: np.ndarray
    xs: np.ndarray          # on screen, signed
    ys: np.ndarray          # line of the first tile, 0-511
    rows: np.ndarray


def slot_lines(ys: np.ndarray) -> np.ndarray:
    """(columns, MAX_SLOTS) screen line of each tile: the sprite space is 512 lines high and a column that goes past its
    end comes back from the top."""
    return (np.asarray(ys)[:, None] + np.arange(MAX_SLOTS) * TILE + TILE - 1) % LINES - TILE + 1


class Columns:
    """Full size sprite columns of a frame that show something on screen."""

    def __init__(self, vram: np.ndarray):
        entries = [entry for entry in ng.sprite_entries(vram)
                   if entry.rows and entry.zoom_x == 15 and entry.zoom_y == 255]
        self.numbers = np.array([entry.number for entry in entries], int)
        self.rows = np.minimum([entry.rows for entry in entries], MAX_SLOTS).astype(int)
        xs, ys = np.array([entry.x for entry in entries], int), np.array([entry.y for entry in entries], int)
        self.xs = np.where(xs > 0x1F0, xs - 0x200, xs)
        self.ys = (ys - ng.FIRST_LINE) & 0x1FF
        shown = (slot_lines(self.ys) < ng.SCREEN_HEIGHT) & (np.arange(MAX_SLOTS) < self.rows[:, None])
        seen = (self.xs < ng.SCREEN_WIDTH) & (self.xs > -TILE) & shown.any(axis=1)
        self.numbers, self.rows, self.xs, self.ys = (one[seen] for one in (self.numbers, self.rows, self.xs, self.ys))

    def runs(self) -> list[tuple[int, int, int, int, int]]:
        """(first number, last number, x, y, rows) of the rows of adjacent columns, consecutive in number."""
        if not len(self.numbers):
            return []
        same = ((np.diff(self.numbers) == 1) & (np.diff(self.xs) == TILE) & (np.diff(self.ys) == 0)
                & (np.diff(self.rows) == 0))
        edges = [0, *(np.flatnonzero(~same) + 1).tolist(), len(self.numbers)]
        return [(int(self.numbers[a]), int(self.numbers[b - 1]), int(self.xs[a]), int(self.ys[a]), int(self.rows[a]))
                for a, b in zip(edges, edges[1:])]

    def strip(self, first: int, last: int) -> Strip | None:
        """The columns of a range, those of the grid that has the most."""
        inside = np.flatnonzero((self.numbers >= first) & (self.numbers <= last))
        if len(inside) < MIN_COLUMNS:
            return None
        grid = self.xs[inside] % TILE * TILE + self.ys[inside] % TILE
        values, counts = np.unique(grid, return_counts=True)
        if counts.max() < MIN_COLUMNS:
            return None
        inside = inside[grid == values[counts.argmax()]]
        return Strip(self.numbers[inside], self.xs[inside], self.ys[inside], self.rows[inside])


def find_ranges(frames, every: int = EVERY, refresh: float = 59.2) -> list[tuple[int, int]]:
    """[(first, last) sprite] of the layers, the most used first; `frames`: the Columns of the samples."""
    needed = max(2, round(STABLE_LAYER_SECONDS * refresh / every))
    rings, fixed = Counter(), Counter()
    for columns in frames:
        runs = columns.runs()
        starts = {(x, y, rows): (first, last) for first, last, x, y, rows in runs}
        for first, last, x, y, rows in runs:
            if last - first + 1 >= FIXED_RUN:
                fixed[first, last] += 1
            after = starts.get((x + (last - first + 1) * TILE, y, rows))
            if after is None or after[0] >= first or not RING[0] <= last - after[0] + 1 <= RING[1]:
                continue
            if last - first + after[1] - after[0] + 2 >= FIXED_RUN:
                rings[after[0], last] += 1
    # ranges that go round may overlap: a game deals the sprites out anew in each level
    chosen = [one for one, count in rings.items() if count >= needed]
    for (first, last), count in fixed.most_common():
        if count < needed:
            continue
        for number, (a, b) in enumerate(chosen):    # a part of a range, or the same one a few columns further on
            if 2 * (min(b, last) - max(a, first) + 1) > min(b - a, last - first) + 1:
                if (a, b) not in rings:
                    chosen[number] = min(a, first), max(b, last)
                break
        else:
            chosen.append((first, last))
    return sorted(chosen, key=lambda one: -rings[one] - sum(
        count for (first, last), count in fixed.items() if one[0] <= first and last <= one[1]))


class NeoGeoLayers:
    """Same interface as `cps_maps.CpsLayers`."""

    def __init__(self, sessions: list, graphics: ng.NeoGeoGraphics | None = None):
        self.sessions = sessions
        self.states = [ng.NeoGeoSessionFrames(session) for session in sessions]
        self.graphics = graphics or ng.NeoGeoGraphics.from_regions(sessions[0].region)
        self.empty = empty_tile_mask(self.graphics)
        self.width, self.height = ng.SCREEN_WIDTH, ng.SCREEN_HEIGHT
        self._colours: dict[bytes, np.ndarray] = {}
        self._keys: dict = {}               # (frame, layer) -> palette
        self._frames = self._list_frames()
        refresh = float(sessions[0].manifest["screen"].get("refresh") or 59.2)
        ranked = find_ranges((self._columns(frame) for frame in self._frames), EVERY, refresh)
        self.ranges = sorted(ranked)
        self._rank = {self.ranges.index(one) + 1: rank for rank, one in enumerate(ranked)}
        self.tile_sizes = {number + 1: TILE for number in range(len(self.ranges))}
        self.periods = {layer: FAR * 4096 for layer in self.tile_sizes}
        self._strips: dict = {}             # (frame, layer) -> Strip
        self._fixtures: dict = {}           # (frame, layer) -> {(column, line) of the map: tile}
        self._recolour: dict = {}           # (layer, palette number, its colours) -> colours to draw with
        self._places = self._follow()

    def _list_frames(self) -> list[tuple]:
        result = []
        for number, (session, state) in enumerate(zip(self.sessions, self.states)):
            cartridge = state.values[ng.ITEM_FIXED_LAYER_SOURCE]
            last = -EVERY
            for index in range(session.nframes):
                if index - last >= EVERY and cartridge[index] and state.has(index):
                    result.append((number, index))
                    last = index
        return result

    def frames(self) -> list[tuple]:
        return self._frames

    def _vram(self, frame: tuple) -> np.ndarray:
        return np.asarray(self.states[frame[0]].vram[frame[1]]).view("<u2")

    def _columns(self, frame: tuple) -> Columns:
        return Columns(self._vram(frame))

    def _tiles(self, vram: np.ndarray, strip: Strip) -> np.ndarray:
        """(columns, MAX_SLOTS) tiles: palette << 24 | flips << 20 | code; -1 = nothing drawn."""
        words = vram[(strip.numbers[:, None] << 6) + np.arange(2 * MAX_SLOTS)].astype(np.int64)
        attributes = words[:, 1::2]
        codes = ((attributes << 12) & 0xF0000 | words[:, ::2]) % len(self.empty)
        tiles = (attributes >> 8) << 24 | (attributes & 3) << 20 | codes
        tiles[self.empty[codes] | (np.arange(MAX_SLOTS) >= strip.rows[:, None])] = -1
        return tiles

    def _follow(self) -> dict:
        """{(frame, layer): (x, y) of the screen on the map}, and the palettes of each stretch."""
        places, before, stretch, used, widest, lasting = {}, {}, {}, {}, Counter(), Counter()
        for frame in self._frames:
            columns, vram = self._columns(frame), self._vram(frame)
            strips = []
            for number, (first, last) in enumerate(self.ranges):
                strip = columns.strip(first, last)
                if strip is not None:
                    strips.append((len(strip.numbers), number + 1, strip))
            taken: set = set()
            for _, layer, strip in sorted(strips, key=lambda one: (-one[0], self._rank[one[1]])):
                if taken & set(strip.numbers.tolist()):
                    continue                        # ranges that overlap: the game uses one at a time
                taken |= set(strip.numbers.tolist())
                tiles = self._tiles(vram, strip)
                self._strips[frame, layer] = strip
                shown = np.where(slot_lines(strip.ys) < self.height, tiles, -1)         # the others may be old
                now = {int(n): (int(x), int(y), row) for n, x, y, row in zip(strip.numbers, strip.xs, strip.ys, shown)}
                step = self._step(before[layer], now) if layer in before and before[layer][0] == frame[0] else None
                if step is None:
                    stretch[layer] = stretch.get(layer, 0) + 1
                    place = stretch[layer] * FAR - int(strip.xs[0]), FAR - int(strip.ys[0])
                else:
                    x, y = before[layer][1]
                    place = x - step[0], y - step[1]
                before[layer] = frame[0], place, now
                places[frame, layer] = place
                key = layer, frame[0], stretch[layer]
                self._keys[frame, layer] = key
                lasting[key] += 1
                widest[key] = max(widest[key], len(strip.numbers))
                used.setdefault(key, set()).update(np.unique(tiles[tiles >= 0] >> 24).tolist())
        for place, key in self._add_fixtures(places, widest, lasting).items():
            used[key].update(tile >> 24 for tile in self._fixtures[place].values())
        self._used = {key: np.repeat(np.isin(np.arange(256), list(palettes)), 16) for key, palettes in used.items()}
        for place, key in self._keys.items():
            if widest[key] < WIDE or lasting[key] < BRIEF:
                del self._strips[place]
        return places

    def _add_fixtures(self, places: dict, widest: Counter, lasting: Counter) -> dict:
        """Finds the columns outside the ranges that are on the grid of a layer and stay at the same point of its map
        while the screen moves: scenery that the game draws with sprites of its own, where the layer draws nothing.
        Fills `_fixtures` and returns the stretch of each (frame, layer) that has some."""
        found, seen_from = {}, {}
        for frame in self._frames:
            layers = [layer for layer in sorted(self.tile_sizes)        # the ground rather than what stands in front
                      if (frame, layer) in self._strips and widest[self._keys[frame, layer]] >= WIDE
                      and lasting[self._keys[frame, layer]] >= BRIEF]
            if not layers:
                continue
            columns, vram = self._columns(frame), self._vram(frame)
            outside = np.ones(len(columns.numbers), bool)
            for first, last in self.ranges:
                outside &= (columns.numbers < first) | (columns.numbers > last)
            rest = Strip(*(one[outside] for one in (columns.numbers, columns.xs, columns.ys, columns.rows)))
            if len(rest.numbers) < FIXTURE_COLUMNS:
                continue
            apart = np.flatnonzero((np.diff(rest.numbers) != 1) | (abs(np.diff(rest.xs)) != TILE)
                                   | (np.diff(rest.ys) % TILE != 0)) + 1
            groups = [one for one in np.split(np.arange(len(rest.numbers)), apart) if len(one) >= FIXTURE_COLUMNS]
            if not groups:
                continue
            lines, tiles = slot_lines(rest.ys), self._tiles(vram, rest)
            for layer in layers:
                x, y = places[frame, layer]
                on_grid = [one for one in groups if (x + int(rest.xs[one[0]])) % TILE == 0
                           and (y + int(rest.ys[one[0]])) % TILE == 0]
                if not on_grid:
                    continue
                cells = {((x + int(rest.xs[one])) // TILE, (y + int(line)) // TILE): int(tile)
                         for group in on_grid for one in group for line, tile in zip(lines[one], tiles[one])
                         if tile >= 0 and line < self.height}
                found[frame, layer] = cells
                for place, tile in cells.items():
                    seen_from.setdefault((layer, place, tile), set()).add((x, y))
                groups = [one for one in groups if not any(one is other for other in on_grid)]
        result = {}
        for (frame, layer), cells in found.items():
            kept = {place: tile for place, tile in cells.items()
                    if len(seen_from[layer, place, tile]) >= FIXTURE_PLACES}
            if kept:
                self._fixtures[frame, layer] = kept
                result[frame, layer] = self._keys[frame, layer]
        return result

    @staticmethod
    def _step(before: tuple, now: dict) -> tuple[int, int] | None:
        """How far the columns moved on screen since the sample before; None if they show another place."""
        _, _, old = before
        votes, partly = Counter(), Counter()
        for number, (x, y, tiles) in now.items():
            one = old.get(number)
            if one is not None:
                both = (one[2] >= 0) & (tiles >= 0)
                same = int((one[2] == tiles)[both].sum())
                if same and 2 * same >= both.sum():         # a column that climbs changes tile by tile
                    whole = np.array_equal(one[2], tiles)
                    (votes if whole else partly)[x - one[0], (y - one[1] + LINES // 2) % LINES - LINES // 2] += same
        votes = votes or partly
        if not votes:                               # games that keep the sprites still and move the tiles along
            where: dict = {}
            for x, y, tiles in old.values():
                if (tiles >= 0).any():
                    where.setdefault(tiles.tobytes(), []).append((x, y))
            for x, y, tiles in now.values():
                for x0, y0 in where.get(tiles.tobytes(), ()):
                    votes[x - x0, (y - y0 + LINES // 2) % LINES - LINES // 2] += 1
        if not votes:
            return None
        return max(votes, key=lambda step: (votes[step], -abs(step[0]) - abs(step[1])))

    def _palette(self, frame: tuple, layer: int) -> bytes:
        """The colours of the palettes that the layer uses in this stretch, the others 0."""
        state = self.states[frame[0]]
        rgb = ng.palette_rgb(state.active_palette(frame[1]),
                             bool(state.values[ng.ITEM_SCREEN_SHADOW][frame[1]])).astype(np.uint32)
        colours = (0xFF000000 | rgb[:, 0] << 16 | rgb[:, 1] << 8 | rgb[:, 2]).astype(np.uint32)
        key = np.where(self._used[self._keys[frame, layer]], colours, 0).astype(np.uint32).tobytes()
        if key not in self._colours:
            self._colours[key] = np.frombuffer(key, np.uint32)
        return key

    def samples(self, frame: tuple) -> dict[int, LayerSample]:
        result = {}
        vram = self._vram(frame)
        for layer in self.tile_sizes:
            strip = self._strips.get((frame, layer))
            if strip is None:
                continue
            x, y = self._places[frame, layer]
            # the rest of the screen is empty, as on a scroll plane
            cells = {(column, row): None for column in range(x // TILE, -(-(x + self.width) // TILE))
                     for row in range(y // TILE, -(-(y + self.height) // TILE))}
            for left, rows, lines, tiles in zip(strip.xs.tolist(), strip.rows.tolist(), slot_lines(strip.ys).tolist(),
                                                self._tiles(vram, strip).tolist()):
                column = (x + left) // TILE
                for line, tile in zip(lines[:rows], tiles):
                    if line >= self.height:
                        continue
                    place = column, (y + line) // TILE
                    if tile >= 0 or place not in cells:
                        cells[place] = tile if tile >= 0 else None
            for place, tile in self._fixtures.get((frame, layer), {}).items():
                if cells.get(place, 0) is None:
                    cells[place] = tile
            if cells:
                result[layer] = LayerSample(frame, x, y, cells, self._palette(frame, layer), layer)
        return result

    def _even_out(self, piece) -> None:
        """One set of colours for each palette that changes while the player looks at it (a sunset, lights that go on
        and off): the one shown for longest. Two states of a palette are the same scenery if a place was seen with
        both; a palette loaded anew for another place is not."""
        parent: dict = {}

        def root(state):
            while parent.setdefault(state, state) != state:
                state = parent[state]
            return state

        shown: dict = {}                    # (palette number, colours) -> samples
        for place, tile in piece.main_tiles().items():
            if tile is None:
                continue
            number, first = tile >> 24, None
            for key in piece.palettes[place]:
                state = number, self._colours[key][number * 16:number * 16 + 16].tobytes()
                shown.setdefault(state, set()).add(key)
                if len(np.unique(np.frombuffer(state[1], np.uint32)[1:])) < 3:
                    continue                # all black or all white, between two scenes
                if first is None:
                    first = root(state)
                elif root(state) != first:
                    parent[root(state)] = first
        best: dict = {}
        counts = {state: sum(piece.palette_counts[key] for key in keys) for state, keys in shown.items()}
        for state, count in counts.items():
            if count > best.get(root(state), (0,))[0]:
                best[root(state)] = count, state
        for state in counts:
            kept = best[root(state)][1]
            if kept != state:
                self._recolour[piece.layer, *state] = np.frombuffer(kept[1], np.uint32)

    def _pixels(self, tile: int, colours: np.ndarray, layer: int = 0) -> np.ndarray:
        pens = self.graphics.sprites[tile & 0xFFFFF]
        if tile & 0x100000:
            pens = pens[:, ::-1]
        if tile & 0x200000:
            pens = pens[::-1]
        number = tile >> 24
        own = colours[number * 16:number * 16 + 16]
        return np.where(pens, self._recolour.get((layer, number, own.tobytes()), own)[pens.astype(np.intp)], 0)

    def hidden(self, frame: tuple) -> np.ndarray | None:
        return None

    def backdrop(self, frames) -> int:
        """ARGB shown where no sprite draws, in most of the frames."""
        words = [self.states[number].active_palette(index)[ng.BACKGROUND_PEN] for number, index in list(frames)[::8]]
        rgb = ng.palette_rgb(np.array([Counter(int(word) for word in words).most_common(1)[0][0]], np.uint16))[0]
        return 0xFF000000 | int(rgb[0]) << 16 | int(rgb[1]) << 8 | int(rgb[2])

    def draw(self, piece) -> np.ndarray:
        """(h, w) ARGB of a piece of map, 0 where nothing is drawn."""
        left, top, right, bottom = piece.bounds
        out = np.zeros((bottom - top, right - left), np.uint32)
        self._even_out(piece)
        for (column, row), (tile, key) in piece.picture().items():
            x, y = column * TILE - left, row * TILE - top
            out[y:y + TILE, x:x + TILE] = self._pixels(tile, self._colours[key], piece.layer)
        return out

    def screen(self, frame: tuple, layers: dict) -> np.ndarray:
        """(h, w) ARGB of some layers as shown in a frame, 0 where nothing is drawn. `layers`: {layer: {palette: palette
        to use instead}}."""
        vram, edge = self._vram(frame), 2 * TILE
        out = np.zeros((self.height + 2 * edge, self.width + 2 * edge), np.uint32)
        for layer in sorted(layers):
            strip = self._strips.get((frame, layer))
            if strip is None:
                continue
            key = self._palette(frame, layer)
            colours = self._colours[layers[layer].get(key, key)]
            for left, lines, tiles in zip(strip.xs.tolist(), slot_lines(strip.ys).tolist(),
                                          self._tiles(vram, strip).tolist()):
                for y, tile in zip(lines, tiles):
                    if tile >= 0 and y < self.height:
                        part = out[edge + y:edge + y + TILE, edge + left:edge + left + TILE]
                        pixels = self._pixels(tile, colours, layer)
                        np.copyto(part, pixels, where=pixels != 0)
            x, y = self._places[frame, layer]
            for (column, row), tile in self._fixtures.get((frame, layer), {}).items():
                left, top = edge + column * TILE - x, edge + row * TILE - y
                part = out[top:top + TILE, left:left + TILE]
                pixels = self._pixels(tile, colours, layer)
                np.copyto(part, pixels, where=(pixels != 0) & (part == 0))
        return out[edge:-edge, edge:-edge]
