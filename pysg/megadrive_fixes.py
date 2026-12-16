"""The corrections of `sprite_fixes` on Mega Drive objects.

A Mega Drive tile has no number of its own: games copy their graphics into the video RAM where there is room. Here the
code of a tile comes from its 32 bytes, so a pose is the same whatever its place in the video RAM and in every session;
tiles are 8x8 pixels. A hardware sprite is the smallest piece: corrections never cut one.

As on the Neo Geo, an object takes in the partial copies of itself, so discards apply only after that."""
from __future__ import annotations

import hashlib
from typing import NamedTuple

import numpy as np

from .boards import sega_megadrive as md
from .sprite_fixes import IndexBuilder, Pose, SpriteFixer, group_tiles, normalized

TILE = 8
TILE_WORDS = 16
BLANK = 0           # code of the empty tile


class Entry(NamedTuple):
    """A hardware sprite with the fields that `sprite_fixes` reads: place in the list, palette line (bits 0-4) and
    flips (bits 5-6)."""
    index: int
    attr: int
    sprite: md.Sprite


class TileCodes:
    """Codes of the video RAM tiles; remembers the graphics of every tile met."""

    def __init__(self):
        self.codes: dict[bytes, int] = {bytes(TILE_WORDS * 2): BLANK}

    def code(self, raw: bytes) -> int:
        code = self.codes.get(raw)
        if code is None:
            code = self.codes[raw] = int.from_bytes(hashlib.sha1(raw).digest()[:6], "big") or 1
        return code

    def entries(self, group: list[md.Sprite], order: dict[int, int], vram: np.ndarray) -> list:
        """An object as [(Entry, [(code, x, y), ...]), ...]; `order`: hardware sprite -> place in the sprite list."""
        result = []
        for sprite in group:
            tiles = []
            for cell in range(sprite.cells_w * sprite.cells_h):
                column, row = divmod(cell, sprite.cells_h)          # numbered down the columns
                first = ((sprite.tile + cell) & (md.TILE_COUNT - 1)) * TILE_WORDS
                tiles.append((self.code(vram[first:first + TILE_WORDS].tobytes()),
                              sprite.x + TILE * (sprite.cells_w - 1 - column if sprite.flip_x else column),
                              sprite.y + TILE * (sprite.cells_h - 1 - row if sprite.flip_y else row)))
            flips = int(sprite.flip_x) | int(sprite.flip_y) << 1
            result.append((Entry(order[sprite.index], sprite.palette | flips << 5, sprite), tiles))
        return result


def entry_sprites(group: list) -> list[md.Sprite]:
    return [entry.sprite for entry, _ in group]


def group_pose(group: list) -> Pose:
    return normalized(group_tiles(group, bool))


def group_pattern(group: list) -> tuple:
    """Identifies an object with its palette lines, wherever it is on the screen."""
    tiles = group_tiles(group, bool)
    left, top = min(tile[1] for tile in tiles), min(tile[2] for tile in tiles)
    return tuple((entry.attr, tuple((code, x - left, y - top) for code, x, y in placed if code)) for entry, placed in group)


class MegaDriveFixer(SpriteFixer):
    def __init__(self, fixes: list[dict]):
        super().__init__(fixes, bool)
        self.discards = self.take_discards()

    def discarded(self, objects: dict) -> set:
        """The keys of the `megadrive_sheets.PatternRecord`s to leave out of the sheets."""
        found = set()
        for key, record in objects.items():
            number = self.discards.get(record.pose)
            if number is not None:
                self.hits[number] += 1
                found.add(key)
        return found


class MegaDriveIndexBuilder(IndexBuilder):
    """The sheet index of Mega Drive objects: a palette is a frame, a colour group a palette line; the graphics of the
    tiles are in the index, because the video RAM of one frame does not hold them all."""

    FAMILY = "megadrive"
    TILE = TILE

    def __init__(self, sessions: list, codes: TileCodes):
        super().__init__(sessions, bool)
        self.codes = codes

    def extra(self) -> dict:
        return {"graphics": {str(code): raw.hex() for raw, code in self.codes.codes.items() if code != BLANK}}


def index_graphics(graphics: dict) -> dict[int, np.ndarray]:
    """code -> (8, 8) pens, from what `extra` saved."""
    if not graphics:
        return {}
    words = np.frombuffer(bytes.fromhex("".join(graphics.values())), np.uint16).reshape(-1, TILE_WORDS)
    return dict(zip((int(code) for code in graphics), md.tile_pixels(words)))
