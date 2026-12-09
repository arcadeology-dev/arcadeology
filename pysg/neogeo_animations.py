"""Neo Geo: the objects of every frame of a dense capture as `animations.Item`s.

Hardware auto-animation is switched off (it cycles tile codes by itself: not a pose change of the game); scenery
columns are left out as in the sheets; an entity is the union of the columns that share a palette and touch,
whatever their sprite numbers (Metal Slug swaps two blocks of hardware sprites at every update); its parts are
its columns side by side at the same height (a body part is drawn as a row of columns: Metal Slug's legs, torso,
gun), each with its place relative to the entity's feet.
"""
from __future__ import annotations

import dataclasses
from collections import Counter

import numpy as np

from . import neogeo_sheets as ns
from .animations import Item
from .boards import snk_neogeo as ng
from .progress import ProgressReporter

PART_X_GAP = 1             # pixels between two columns of one part (side by side)
PART_Y_SLACK = 2           # pixels a piece may stick out of the part it joins


class NeoGeoObjects:
    """Objects of a dense session, frame by frame; `layouts[pattern]` renders a pattern."""

    shot_lag = 1            # a screenshot of frame index i shows the VRAM of index i - 1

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
        return list(self.iter_frames(first, last, label))

    def iter_frames(self, first: int = 0, last: int | None = None, label: str = ""):
        """(frame index, items) one frame at a time (nothing kept: see `animations.collect`)."""
        indexes = [index for index in self.indexes() if index >= first and (last is None or index <= last)]
        empty = ns.empty_tile_mask(self.graphics)
        layer_frames = Counter()
        for index in indexes[::5]:
            layer_frames.update(ns.layer_runs(ns.light_columns(np.asarray(self.frames.vram[index]).view("<u2")),
                                              ns.STABLE_MIN_ROWS))
        stable = ns.stable_scenery_layers(layer_frames, 5)
        progress = ProgressReporter(len(indexes), label)
        for index in indexes:
            frame = dataclasses.replace(self.frames.frame(index), animation_disabled=True)
            progress.advance()
            if frame.fixed_layer_source == 0:          # BIOS screens
                continue
            _, objects = ns.split_scenery(ns.frame_columns(frame, empty, self.graphics.zoomy), stable)
            yield index, [self._item(group) for group in entities(objects)]

    def _item(self, group: list) -> Item:
        layout = ns.pattern_layout(group)
        x0, y0 = min(c.x for c in group), min(c.y for c in group)
        x1, y1 = max(c.x + c.width for c in group), max(c.y + c.height for c in group)
        parts = []
        for part in split_parts(group):
            left, right = min(c.x for c in part), max(c.x + c.width for c in part)
            bottom = max(c.y + c.height for c in part)
            # place: centre x from the entity's centre, bottom from the entity's bottom (the feet)
            parts.append((self.pattern(ns.pattern_layout(part)), (left + right - x0 - x1) // 2, bottom - y1))
        return Item(self.pattern(layout), x0, y0, x1 - x0, y1 - y0, frozenset(ns.pattern_palettes(layout)),
                    tuple(parts))

    def render(self, pattern: int, index: int) -> np.ndarray:
        """(h, w) ARGB of a pattern with the palette of frame `index`."""
        palette = self.frames.frame(index).active_palette()
        layout = self.layouts[pattern]
        return ns.render_layout(layout, {p: palette[p * 16:p * 16 + 16] for p in ns.pattern_palettes(layout)},
                                self.graphics)


def entities(objects: list) -> list[list]:
    """Columns sharing a palette whose boxes touch, joined (union-find), in sprite order. Only the columns of one
    palette are compared with each other (the groups do not depend on the order of the joins)."""
    parent = list(range(len(objects)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    boxes = [(c.x - ns.TOUCH_GAP, c.y - ns.TOUCH_GAP, c.x + c.width, c.y + c.height) for c in objects]
    by_palette: dict[int, list[int]] = {}
    for i, column in enumerate(objects):
        for palette in column.palettes:
            by_palette.setdefault(palette, []).append(i)
    for members in by_palette.values():
        for n, i in enumerate(members):
            ax0, ay0, ax1, ay1 = boxes[i]
            for j in members[n + 1:]:
                bx0, by0, bx1, by1 = boxes[j]
                # ns._touch: a.x - gap <= b.x + b.w and b.x - gap <= a.x + a.w (same for y)
                if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
                    root_i, root_j = find(i), find(j)
                    if root_i != root_j:
                        parent[root_i] = root_j
    groups: dict[int, list] = {}
    for i, column in enumerate(objects):
        groups.setdefault(find(i), []).append(column)
    return list(groups.values())


def split_parts(group: list) -> list[list]:
    """Columns grouped into body parts: side by side (no more than PART_X_GAP pixels apart), same top, same height.
    Tile codes do not tell the parts apart: Metal Slug 2 keeps legs and torso a few codes from each other."""
    with_tiles = sorted((column for column in group if any(column.tiles)), key=lambda c: (c.y, c.height, c.x))
    parts: list[list] = []
    for column in with_tiles:
        last = parts[-1][-1] if parts else None
        if (last is not None and last.y == column.y and last.height == column.height
                and 0 <= column.x - (last.x + last.width) <= PART_X_GAP):
            parts[-1].append(column)
        else:
            parts.append([column])
    # a piece next to a part and within its height belongs to it (the gun or an arm beside the torso; the legs
    # reach below the torso and stay apart)
    merged = True
    while merged:
        merged = False
        for a in range(len(parts)):
            for b in range(len(parts)):
                if a != b and _beside(parts[a], parts[b]) and _within(parts[b], parts[a]):
                    parts[a] = parts[a] + parts[b]
                    del parts[b]
                    merged = True
                    break
            if merged:
                break
    return sorted(parts, key=lambda part: min(c.x for c in part))


def _span(part: list, axis: str) -> tuple[int, int]:
    if axis == "x":
        return min(c.x for c in part), max(c.x + c.width for c in part)
    return min(c.y for c in part), max(c.y + c.height for c in part)


def _beside(a: list, b: list) -> bool:
    (a0, a1), (b0, b1) = _span(a, "x"), _span(b, "x")
    return b0 - a1 <= PART_X_GAP and a0 - b1 <= PART_X_GAP


def _within(inner: list, outer: list) -> bool:
    (i0, i1), (o0, o1) = _span(inner, "y"), _span(outer, "y")
    return i0 >= o0 - PART_Y_SLACK and i1 <= o1 + PART_Y_SLACK
