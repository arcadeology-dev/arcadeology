"""Neo Geo: the objects of every frame of a dense capture as `animations.Item`s.

Hardware auto-animation is switched off (it cycles tile codes by itself: not a pose change of the game); scenery
columns and reflections in the water are left out as in the sheets; an entity is the union of the columns that share a palette and touch,
whatever their sprite numbers (Metal Slug swaps two blocks of hardware sprites at every update); its parts are
its columns side by side at the same height (a body part is drawn as a row of columns: Metal Slug's legs, torso,
gun), each with its place relative to the entity's feet.
"""
from __future__ import annotations

import dataclasses
from collections import Counter
from typing import NamedTuple

import numpy as np

from . import neogeo_sheets as ns
from .animations import Item
from .boards import snk_neogeo as ng
from .animation_fixes import REMOVED, AnimationFixer, Unit, changed, regroup
from .neogeo_fixes import layout_tiles
from .progress import ProgressReporter
from .sprite_fixes import TILE, game_fixes, normalized

PART_X_GAP = 1             # pixels between two columns of one part (side by side)
PART_Y_SLACK = 2           # pixels a piece may stick out of the part it joins


class _Tile(NamedTuple):
    """A tile of a column in the terms of `sprite_fixes`: index = (sprite number, slot), flips in bits 5-6."""
    index: tuple
    attr: int


class _Corrections:
    """The corrections of the game on the columns of a frame."""

    def __init__(self, fixes: list[dict], graphics):
        self.fixer = AnimationFixer(fixes, bool)
        self.masks = ns.ColumnMasks(graphics)
        self._wanted: dict[tuple, bool] = {}        # layout -> its pose is in a correction

    def _is_wanted(self, layout: tuple) -> bool:
        found = self._wanted.get(layout)
        if found is None:
            found = self._wanted[layout] = normalized(layout_tiles(layout)) in self.fixer.wanted
        return found

    def units(self, columns: list) -> list[Unit] | None:
        """`columns`: the object columns as the sheets see them (auto-animation on). None = nothing to correct."""
        groups = ns.group_objects(columns, self.masks)
        placed = [ns.placed_object(group, {}) for group in groups]
        if not any(self._is_wanted(one.layout) for one in placed):
            return None
        tiles = []
        for number, (group, one) in enumerate(zip(groups, placed)):
            # a shrunk object takes no part in a join (as in the sheets): far from everything
            left = one.left if one.full else (number + 1) << 20
            entries = []
            for column, (x, y, shown, first) in zip(group, ns.layout_parts(group)):
                entries += [(_Tile((column.number, first + slot), (int(tile[2]) | int(tile[3]) << 1) << 5),
                             [(tile[0], left + x, one.top + y + TILE * slot)])
                            for slot, tile in enumerate(shown) if tile is not None]
            tiles.append(entries)
        units = self.fixer.apply(tiles)
        return units if changed(units, sum(len(group) for group in tiles)) else None

    def entities(self, objects: list, sheet_columns: list) -> list[list]:
        """The entities of the columns `objects`, corrected."""
        units = self.units(sheet_columns)
        if units is None:
            return entities(objects)
        owner = {entry.index: unit for unit in units for entry, _ in unit.group}
        known = {column.number: column for column in sheet_columns}
        pieces, unit_of = [], {}
        for column in objects:
            owners: dict[int, tuple] = {}           # the units with tiles in this column, and their slots
            for slot, tile in enumerate(column.tiles):
                if tile is None:
                    continue
                unit = owner.get((column.number, slot))
                if unit is None and column.number in known and known[column.number].tiles[slot] is not None:
                    unit = REMOVED
                owners.setdefault(id(unit), (unit, []))[1].append(slot)
            for unit, slots in owners.values():
                piece = column if len(owners) == 1 else _cut(column, slots)
                pieces.append(piece)
                if unit is not None:
                    unit_of[id(piece)] = unit
        return regroup(entities(pieces), unit_of, lambda c: (c.x, c.y, c.x + c.width, c.y + c.height),
                       lambda c: c.palettes)


def _cut(column: ns.Column, slots: list[int]) -> ns.Column:
    """The part of a column with the tiles of `slots`."""
    first, last = min(slots), max(slots)
    return dataclasses.replace(
        column, y=column.y + round(TILE * first * (column.zoom_y + 1) / 256), rows=last - first + 1,
        tiles=tuple(column.tiles[slot] if slot in slots else None for slot in range(first, last + 1)))


class NeoGeoObjects:
    """Objects of a dense session, frame by frame; `layouts[pattern]` renders a pattern."""

    shot_lag = 1            # a screenshot of frame index i shows the VRAM of index i - 1

    def __init__(self, session):
        self.session = session
        self.graphics = ng.NeoGeoGraphics.from_regions(session.region)
        self.frames = ng.NeoGeoSessionFrames(session)
        self.layouts: list[tuple] = []
        self._ids: dict[tuple, int] = {}
        fixes = game_fixes(str(session.manifest.get("setname")), session.manifest.get("parent"))
        self.corrections = _Corrections(fixes, self.graphics) if fixes else None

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
            chosen = {column.number for column in objects}
            mirrored = ns.reflections(objects)
            if mirrored:
                objects = [column for column in objects if column.number not in mirrored]
            if self.corrections is None:
                groups = entities(objects)
            else:
                shown = ns.frame_columns(self.frames.frame(index), empty, self.graphics.zoomy)
                groups = self.corrections.entities(objects, [c for c in shown if c.number in chosen])
            yield index, [self._item(group) for group in groups]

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
