"""The two scroll planes of the Mega Drive for `maps`.

Games copy the tiles they need into video memory as the level scrolls, so a tile has no number of its own: it is known
by its pixels. The 8x8 tiles are taken four by four, in the 16x16 blocks the levels are made of. The window plane
(scores, messages) is left out, and so is what it covers."""
from __future__ import annotations

from collections import Counter

import numpy as np

from .boards import sega_megadrive as md
from .maps import LayerSample

PLANE_B, PLANE_A = 1, 2                 # layer numbers, the farthest first
PLANES = {PLANE_B: 1, PLANE_A: 0}       # layer -> `which` of the decoder
BLOCK = 16
EVERY = 10                              # frames between two samples, at least: a plane repeats every 256 pixels


def plane_scroll(frame: md.MegaDriveFrame, which: int) -> tuple[int, int]:
    """Position of the screen on a plane; with line or column scroll, where most of it is."""
    mode, height = frame.reg(11), frame.height
    ys = np.arange(height)
    lines = {0: ys * 0, 1: ys & 7, 2: ys & ~7, 3: ys}[mode & 3]
    table = ((frame.reg(13) & 0x3F) << 10) >> 1
    x = Counter((np.asarray(frame.vram)[table + lines * 2 + which] & 0x3FF).tolist()).most_common(1)[0][0]
    columns = np.arange(which, 2 * (frame.width // 16), 2) if mode & 4 else np.array([which])
    y = Counter((np.asarray(frame.vsram)[columns] & 0x3FF).tolist()).most_common(1)[0][0]
    cells_w, cells_h = frame.plane_cells
    return -int(x) % (cells_w * 8), int(y) % (cells_h * 8)


class MegaDriveLayers:
    """Same interface as `cps_maps.CpsLayers`."""

    tile_sizes = {PLANE_B: BLOCK, PLANE_A: BLOCK}
    periods = {PLANE_B: 512, PLANE_A: 512}      # each sample tells its own: the planes have several sizes

    def __init__(self, sessions: list):
        self.states = [md.MegaDriveSessionFrames(session) for session in sessions]
        self.sessions = sessions
        screen = sessions[0].manifest["screen"]
        self.width, self.height = int(screen["width"]), int(screen["height"])
        self.tiles: list[np.ndarray] = [np.zeros((8, 8), np.uint8)]     # pens 0-63 (palette line included)
        self._tile_numbers: dict[bytes, int] = {self.tiles[0].tobytes(): 0}
        self.blocks: list[tuple] = []                                   # four tiles: upper two, lower two
        self._block_numbers: dict[tuple, int] = {}
        self._known: dict[tuple, int] = {}                              # (data in video memory, attributes) -> tile
        self._colours: dict[bytes, np.ndarray] = {}

    def frames(self) -> list[tuple]:
        result = []
        for number, (session, state) in enumerate(zip(self.sessions, self.states)):
            last = -EVERY
            for index in range(session.nframes):
                if index - last >= EVERY and state.has(index):
                    result.append((number, index))
                    last = index
        return result

    def _state(self, frame: tuple) -> md.MegaDriveFrame:
        return self.states[frame[0]].frame(frame[1])

    def _palette(self, state: md.MegaDriveFrame) -> bytes:
        rgb = md.cram_rgb(state.cram).astype(np.uint32)
        colours = 0xFF000000 | rgb[:, 0] << 16 | rgb[:, 1] << 8 | rgb[:, 2]
        key = colours.astype(np.uint32).tobytes()
        self._colours.setdefault(key, colours.astype(np.uint32))
        return key

    def _tile(self, vram: np.ndarray, entry: int) -> int:
        """The number of the picture of a name table entry."""
        first = (entry & 0x7FF) * 16
        known = vram[first:first + 16].tobytes(), entry & 0x7800
        number = self._known.get(known)
        if number is None:
            pens = md.tile_pixels(np.asarray(vram[first:first + 16], np.uint16)[None])[0]
            if entry & 0x0800:
                pens = pens[:, ::-1]
            if entry & 0x1000:
                pens = pens[::-1]
            pens = np.where(pens, pens + (entry >> 13 & 3) * 16, 0).astype(np.uint8)
            number = self._tile_numbers.setdefault(pens.tobytes(), len(self.tiles))
            if number == len(self.tiles):
                self.tiles.append(pens)
            self._known[known] = number
        return number

    def samples(self, frame: tuple) -> dict[int, LayerSample]:
        state = self._state(frame)
        if not state.display_enabled or (state.width, state.height) != (self.width, self.height):
            return {}
        palette, vram = self._palette(state), np.asarray(state.vram, np.uint16)
        window = md.window_area(state)
        free_rows, free_columns = ~window.all(axis=1), ~window.all(axis=0)
        cells_w, cells_h = state.plane_cells
        result = {}
        for depth, (layer, which) in enumerate(PLANES.items()):
            x, y = plane_scroll(state, which)
            # whole blocks only: the game keeps other things beyond the edge of the screen
            columns = [c for c in range(-(-x // BLOCK), (x + self.width) // BLOCK)
                       if free_columns[c * BLOCK - x:(c + 1) * BLOCK - x].all()]
            rows = [r for r in range(-(-y // BLOCK), (y + self.height) // BLOCK)
                    if free_rows[r * BLOCK - y:(r + 1) * BLOCK - y].all()]
            if not rows or not columns:
                continue
            base = (state.reg(2) & 0x38) << 10 if which == 0 else (state.reg(4) & 0x07) << 13
            tile_rows = np.array([[2 * r, 2 * r + 1] for r in rows]).ravel() % cells_h
            tile_columns = np.array([[2 * c, 2 * c + 1] for c in columns]).ravel() % cells_w
            entries = vram[(base >> 1) + tile_rows[:, None] * cells_w + tile_columns[None]] & 0x7FFF
            values, where = np.unique(entries, return_inverse=True)
            numbers = np.array([self._tile(vram, int(entry)) for entry in values])[where.reshape(entries.shape)]
            blocks = np.stack([numbers[::2, ::2], numbers[::2, 1::2], numbers[1::2, ::2], numbers[1::2, 1::2]], -1)
            cells = {}
            for row, line in zip(rows, blocks.tolist()):
                for column, block in zip(columns, line):
                    cells[column, row] = self._block(tuple(block)) if any(block) else None
            result[layer] = LayerSample(frame, x, y, cells, palette, depth, (cells_w * 8, cells_h * 8))
        return result

    def _block(self, tiles: tuple) -> int:
        number = self._block_numbers.setdefault(tiles, len(self.blocks))
        if number == len(self.blocks):
            self.blocks.append(tiles)
        return number

    def hidden(self, frame: tuple) -> np.ndarray | None:
        """Mask of the screen where something that is not scenery replaces the layers."""
        return md.window_area(self._state(frame))

    def backdrop(self, frames) -> int:
        """ARGB shown where no layer draws, in most of the frames; 0 = not used."""
        colours = Counter()
        for frame in list(frames)[::8]:
            state = self._state(frame)
            colours[int(self._colours[self._palette(state)][state.reg(7) & 0x3F])] += 1
        return colours.most_common(1)[0][0]

    def draw(self, piece) -> np.ndarray:
        """(h, w) ARGB of a piece of map, 0 where nothing is drawn."""
        left, top, right, bottom = piece.bounds
        out = np.zeros((bottom - top, right - left), np.uint32)
        for (column, row), (block, key) in piece.picture().items():
            a, b, c, d = (self.tiles[number] for number in self.blocks[block])
            pens = np.block([[a, b], [c, d]])
            x, y = column * BLOCK - left, row * BLOCK - top
            out[y:y + BLOCK, x:x + BLOCK] = np.where(pens & 15, self._colours[key][pens], 0)
        return out

    def screen(self, frame: tuple, layers: dict) -> np.ndarray:
        """(h, w) ARGB of some planes as shown in a frame, 0 where nothing is drawn or the window covers them.
        `layers`: {layer: {palette: palette to use instead}}."""
        state = self._state(frame)
        tiles, key, free = md.decode_tiles(state.vram), self._palette(state), ~md.window_area(state)
        out = np.zeros((self.height, self.width), np.uint32)
        for high in (False, True):
            for layer, which in PLANES.items():
                if layer in layers:
                    plane = md.scroll_plane(state, tiles, which)
                    shown = (plane.pens != 0) & (plane.high == high) & free
                    out[shown] = self._colours[layers[layer].get(key, key)][plane.pens[shown]]
        return out
