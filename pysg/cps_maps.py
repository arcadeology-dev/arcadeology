"""The scroll layers of CPS-1 and CPS-2 games for `maps`: three 64x64 tile maps whose registers were captured."""
from __future__ import annotations

import numpy as np

from .boards.capcom_cps2 import SCREEN_ORIGIN_X, SCREEN_ORIGIN_Y
from .cps2_tilemaps import session_has_tilemap_samples
from .maps import LayerSample

MAP_TILES = 64
SCROLL_X, SCROLL_Y = {1: 6, 2: 8, 3: 10}, {1: 7, 2: 9, 3: 11}      # CPS-A register words
ROW_TABLE, ROW_START, VIDEO_CONTROL = 4, 0x20 // 2, 0x22 // 2
ROW_SCROLL = 1                                                      # video control bit: scroll2 moves line by line
ATTR_SHOWN = 0x7F                                                   # colour and flips, not the priority group


def _signed(value: int) -> int:
    return (value + 0x8000) % 0x10000 - 0x8000


class CpsLayers:
    """`board`: capcom_cps2 (or Cps2Board) or a Cps1Board."""

    def __init__(self, sessions: list, graphics, board):
        self.sessions, self.graphics, self.board = sessions, graphics, board
        screen = sessions[0].manifest["screen"]
        self.width, self.height = int(screen["width"]), int(screen["height"])
        self.sets = {layer: board.tilemap_decoded_sets(graphics, layer) for layer in board.TILEMAP_LAYERS}
        self.drawn = {layer: [np.any(tiles != board.TRANSPARENT, axis=(1, 2)) for tiles in sets]
                      for layer, sets in self.sets.items()}
        self.tile_sizes = board.TILEMAP_TILE_SIZE
        self.periods = {layer: size * MAP_TILES for layer, size in self.tile_sizes.items()}
        self.state: dict[tuple, tuple] = {}         # frame -> (graphics RAM, CPS-A, palette, layer order)
        self._colours: dict[bytes, np.ndarray] = {}
        for number, session in enumerate(sessions):
            if not session_has_tilemap_samples(session):
                continue
            frames, gfxram = session.sampled_share_frames(":gfxram")
            _, regs = session.sampled_share_frames(":cps_a_regs")
            cps_b = session.share_frames(":cps_b_regs")
            index_of = {int(frame["frame"]): index for index, frame in enumerate(session.frames)}
            for sample, frame_number in enumerate(frames):
                index = index_of.get(int(frame_number))
                if index is not None and index < len(cps_b):
                    self.state[number, index] = gfxram, regs, sample, cps_b

    def frames(self) -> list[tuple]:
        return sorted(self.state)

    def _read(self, frame: tuple):
        """(graphics RAM, CPS-A registers as bytes, visible layers from the farthest, palette) of a frame."""
        gfxram, regs, sample, cps_b = self.state[frame]
        number, index = frame
        session, board = self.sessions[number], self.board
        control = int(np.asarray(cps_b[index], np.uint8).view(">u2")[board.LAYER_CONTROL_OFFSET // 2])
        registers = np.array(regs[sample], np.uint8)
        enabled = board.enabled_tilemap_layers(control, int(registers.view(">u2")[VIDEO_CONTROL]))
        order = []
        for shift in (6, 8, 10, 12):
            layer = control >> shift & 3
            if layer and enabled.get(layer) and layer not in order:
                order.append(layer)
        shown = min(index + board.TILEMAP_LAG_FRAMES, session.nframes - 1)
        return gfxram[sample], registers, order, session.palettes[session.frames[shown]["pal"]]

    def _whole_scroll(self, gfxram, registers: np.ndarray) -> np.ndarray:
        """The registers without line scroll: scroll2 as a whole moves like most of its lines."""
        words = registers.view(">u2")
        if not int(words[VIDEO_CONTROL]) & ROW_SCROLL:
            return registers
        registers = registers.copy()
        words = registers.view(">u2")
        table = ((int(words[ROW_TABLE]) * 0x100) & 0x3FFFF & ~0x7FF) // 2
        lines = (np.arange(self.height) + SCREEN_ORIGIN_Y + int(words[ROW_START])) & 0x3FF
        offsets, counts = np.unique(np.asarray(gfxram, np.uint8).view(">u2")[table + lines], return_counts=True)
        words[SCROLL_X[2]] = (int(words[SCROLL_X[2]]) + int(offsets[counts.argmax()])) & 0xFFFF
        words[VIDEO_CONTROL] = int(words[VIDEO_CONTROL]) & ~ROW_SCROLL
        return registers

    def _layer_palette(self, palette, layer: int) -> bytes:
        first = self.board.TILEMAP_COLOR_BASE[layer] * self.board.COLOR_GRANULARITY
        colours = np.asarray(palette[first:first + 32 * self.board.COLOR_GRANULARITY], np.uint32)
        key = colours.tobytes()
        self._colours.setdefault(key, colours)
        return key

    def samples(self, frame: tuple) -> dict[int, LayerSample]:
        """{layer: sample} of the layers shown in a frame."""
        gfxram, registers, order, palette = self._read(frame)
        registers = self._whole_scroll(gfxram, registers)
        words, board, result = registers.view(">u2"), self.board, {}
        for depth, layer in enumerate(order):
            size = board.TILEMAP_TILE_SIZE[layer]
            x = _signed(int(words[SCROLL_X[layer]])) + SCREEN_ORIGIN_X
            y = _signed(int(words[SCROLL_Y[layer]])) + SCREEN_ORIGIN_Y
            columns = np.arange(x // size, (x + self.width - 1) // size + 1)
            rows = np.arange(y // size, (y + self.height - 1) // size + 1)
            view = board.tilemap_view(gfxram, registers, layer, self.width, self.height)
            at = np.ix_(np.maximum(rows * size - y, 0), np.maximum(columns * size - x, 0))      # one point per tile
            codes, sets = view.code[at].tolist(), view.gfx_set[at].tolist()
            attrs = (view.attr[at] & ATTR_SHOWN).tolist()
            drawn, cells = self.drawn[layer], {}
            for r, row in enumerate(rows.tolist()):
                for c, column in enumerate(columns.tolist()):
                    code, part = codes[r][c], sets[r][c]
                    shown = code < len(drawn[part]) and drawn[part][code]
                    cells[column, row] = (code, part, attrs[r][c]) if shown else None
            result[layer] = LayerSample(frame, x, y, cells, self._layer_palette(palette, layer), depth)
        return result

    def hidden(self, frame: tuple) -> np.ndarray | None:
        """Mask of the screen where something that is not scenery replaces the layers."""
        return None

    def backdrop(self, frames) -> int:
        """ARGB shown where no layer draws, in most of the frames; 0 = not used."""
        return 0

    def draw(self, piece) -> np.ndarray:
        """(h, w) ARGB of a piece of map, 0 where nothing is drawn."""
        left, top, right, bottom = piece.bounds
        out = np.zeros((bottom - top, right - left), np.uint32)
        size, transparent = piece.tile_size, self.board.TRANSPARENT
        for (column, row), ((code, part, attr), key) in piece.picture().items():
            pens = self.sets[piece.layer][part][code]
            if attr & 0x20:
                pens = pens[:, ::-1]
            if attr & 0x40:
                pens = pens[::-1]
            colours = self._colours[key][(attr & 0x1F) * self.board.COLOR_GRANULARITY:][:16]
            x, y = column * size - left, row * size - top
            out[y:y + size, x:x + size] = np.where(pens != transparent, colours[pens] | 0xFF000000, 0)
        return out

    def screen(self, frame: tuple, layers: dict) -> np.ndarray:
        """(h, w) ARGB of some layers as the hardware shows them in a frame, 0 where nothing is drawn.
        `layers`: {layer: {palette: palette to use instead}}."""
        gfxram, registers, order, palette = self._read(frame)
        board = self.board
        out = np.zeros((self.height, self.width), np.uint32)
        for layer in order:
            if layer not in layers:
                continue
            view = board.tilemap_view(gfxram, registers, layer, self.width, self.height)
            pens = np.full(out.shape, board.TRANSPARENT, np.uint8)
            for part, decoded in enumerate(self.sets[layer]):
                valid = (view.code < len(decoded)) & (view.gfx_set == part)
                pens[valid] = decoded[view.code[valid], view.pixel_y[valid], view.pixel_x[valid]]
            opaque = pens != board.TRANSPARENT
            key = self._layer_palette(palette, layer)
            colours = self._colours[layers[layer].get(key, key)]
            colour = (view.attr & 0x1F).astype(np.int64) * board.COLOR_GRANULARITY + pens
            out[opaque] = colours[colour[opaque]] | 0xFF000000
        return out
