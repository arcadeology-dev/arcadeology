"""Neo Geo: the objects of every frame of a dense capture as `animations.Item`s.

Hardware auto-animation is switched off (it cycles tile codes by itself: not a pose change of the game); scenery
columns are left out as in the sheets; an entity is the union of the columns that share a palette and touch,
whatever their sprite numbers (Metal Slug swaps two blocks of hardware sprites at every update); its parts are
its columns grouped by tile codes close in ROM.
"""
from __future__ import annotations

import dataclasses
from collections import Counter

import numpy as np

from . import neogeo_sheets as ns
from .animations import Item
from .boards import snk_neogeo as ng
from .progress import ProgressReporter

PART_GAP = 256             # tile codes further apart than this start a new part


class NeoGeoObjects:
    """Objects of a dense session, frame by frame; `layouts[pattern]` renders a pattern."""

    def __init__(self, session):
        self.session = session
        self.graphics = ng.NeoGeoGraphics.from_regions(session.region)
        self.frames = ng.NeoGeoSessionFrames(session)
        self.layouts: list[tuple] = []
        self._ids: dict[tuple, int] = {}

    def indexes(self) -> list[int]:
        vram = self.frames.vram
        if hasattr(vram, "frame_indexes"):
            return [index for index in vram.frame_indexes() if self.frames.has(index)]
        return [index for index in range(len(vram)) if self.frames.has(index)]

    def pattern(self, layout: tuple) -> int:
        pattern = self._ids.get(layout)
        if pattern is None:
            pattern = self._ids[layout] = len(self.layouts)
            self.layouts.append(layout)
        return pattern

    def collect(self, first: int = 0, last: int | None = None, label: str = "") -> list[tuple[int, list[Item]]]:
        indexes = [index for index in self.indexes() if index >= first and (last is None or index <= last)]
        empty = ns.empty_tile_mask(self.graphics)
        layer_frames = Counter()
        for index in indexes[::5]:
            layer_frames.update(ns.layer_runs(ns.light_columns(np.asarray(self.frames.vram[index]).view("<u2")),
                                              ns.STABLE_MIN_ROWS))
        stable = ns.stable_scenery_layers(layer_frames, 5)
        progress = ProgressReporter(len(indexes), label)
        result = []
        for index in indexes:
            frame = dataclasses.replace(self.frames.frame(index), animation_disabled=True)
            progress.advance()
            if frame.fixed_layer_source == 0:          # BIOS screens
                continue
            _, objects = ns.split_scenery(ns.frame_columns(frame, empty, self.graphics.zoomy), stable)
            result.append((index, [self._item(group) for group in entities(objects)]))
        return result

    def _item(self, group: list) -> Item:
        layout = ns.pattern_layout(group)
        x0, y0 = min(c.x for c in group), min(c.y for c in group)
        x1, y1 = max(c.x + c.width for c in group), max(c.y + c.height for c in group)
        parts = []
        for part in split_parts(group):
            codes = sorted(tile[0] for column in part for tile in column.tiles if tile)
            parts.append((self.pattern(ns.pattern_layout(part)), codes[len(codes) // 2]))
        return Item(self.pattern(layout), x0, y0, x1 - x0, y1 - y0, frozenset(ns.pattern_palettes(layout)),
                    tuple(parts))

    def render(self, pattern: int, index: int) -> np.ndarray:
        """(h, w) ARGB of a pattern with the palette of frame `index`."""
        palette = self.frames.frame(index).active_palette()
        layout = self.layouts[pattern]
        return ns.render_layout(layout, {p: palette[p * 16:p * 16 + 16] for p in ns.pattern_palettes(layout)},
                                self.graphics)


def entities(objects: list) -> list[list]:
    """Columns sharing a palette whose boxes touch, joined (union-find), in sprite order."""
    parent = list(range(len(objects)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(objects):
        for j in range(i + 1, len(objects)):
            b = objects[j]
            if a.palettes & b.palettes and ns._touch(a, b):
                parent[find(i)] = find(j)
    groups: dict[int, list] = {}
    for i, column in enumerate(objects):
        groups.setdefault(find(i), []).append(column)
    return list(groups.values())


def split_parts(group: list) -> list[list]:
    """Columns grouped by tile codes: sorted by their smallest code, a gap larger than PART_GAP starts a part."""
    with_tiles = [column for column in group if any(column.tiles)]
    ordered = sorted(with_tiles, key=lambda column: min(tile[0] for tile in column.tiles if tile))
    parts: list[list] = []
    highest = None
    for column in ordered:
        codes = [tile[0] for tile in column.tiles if tile]
        if not parts or min(codes) - highest > PART_GAP:
            parts.append([])
            highest = max(codes)
        parts[-1].append(column)
        highest = max(highest, max(codes))
    return parts
