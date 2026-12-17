"""Neo Geo sprite sheets from captured VRAM: observed objects and scenery columns, at full size.

Everything on a Neo Geo screen except the fix layer is a sprite column (1 tile wide, up to 32 tiles tall). Games
such as Metal Slug rarely use sticky chains: an object is a run of consecutive sprite numbers placed side by side,
and the scrolling scenery is a row of tall columns (16 tiles) at the same height. So each sampled frame is split in:

* scenery: columns at least SCENERY_MIN_ROWS tiles tall belonging to a layer (same top line and height) that has a
  run of SCENERY_MIN_RUN adjacent consecutive columns. A scenery column shows a fixed slice of the level, so unique
  columns in order of first appearance rebuild the level strip by strip;
* objects: the remaining columns, grouped by consecutive sprite number, shared palette and touching screen boxes.

Patterns are keyed by their tiles and relative layout (position independent); the colour shown is the most frequent
palette content observed for the pattern. Shrunk sprites are drawn unshrunk (relative positions rescaled).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .i18n import tr

from .boards import snk_neogeo as ng
from .neogeo_fixes import Placed

SCENERY_MIN_ROWS = 12  # 8 caught moving objects (Metal Slug demo: 8-tile runs whose top changes every frame)
SCENERY_MIN_RUN = 6
# temporal rule (collect): a layer is scenery when its run of adjacent columns exists for this long in a session;
# then its columns of at least STABLE_MIN_ROWS tiles are scenery even in frames where the run is shorter
STABLE_LAYER_SECONDS = 5
STABLE_MIN_ROWS = 2
TOUCH_GAP = 2           # pixels between two columns' screen boxes that still count as touching
PIXEL_GAP = 2           # pixels between two columns' opaque pixels that still count as one object
MAX_SLOTS = 32
REFLECTION_X_GAP = 1    # pixels a reflection may stand beside the column that it mirrors
# Neo Geo BIOS_USER_MODE (captured as the per-frame read "user_mode"): 2 = game in progress; other frames (boot,
# title, demo) go to the ATTRACT_LEVEL collection, published as the "attract" folder and ranked after the levels
BIOS_MODE_GAME = 2
ATTRACT_LEVEL = 0
# objects sheet: one panel per size class (largest side in pixels), each with its own number of columns
SIZE_CLASSES = ((64, "small", 24), (128, "medium", 12), (None, "large", 5))
SCENERY_SHEET_COLUMNS = 40
# cap on a panel row (unscaled pixels): classes with very wide objects get fewer columns, so that a page stays
# within Pillow's image size limit (the mslug tour had objects far wider than the screen)
MAX_ROW_WIDTH = 1600


@dataclass(frozen=True)
class Column:
    number: int
    x: int              # screen x (signed: sprites starting left of the screen are negative)
    y: int              # screen y of slot 0 (signed)
    rows: int           # slots shown (1-32)
    zoom_x: int
    zoom_y: int
    tiles: tuple        # per slot: (code, palette, flip_x, flip_y) or None for an empty / transparent tile
    raw_y: int          # sprite-space y, layer key for scenery
    raw_rows: int

    @property
    def width(self) -> int:
        return self.zoom_x + 1

    @property
    def height(self) -> int:
        return max(1, round(self.rows * 16 * (self.zoom_y + 1) / 256))

    @property
    def palettes(self) -> frozenset:
        return frozenset(tile[1] for tile in self.tiles if tile is not None)


def _signed(value: int, limit: int) -> int:
    return value - 0x200 if value >= limit else value


def empty_tile_mask(graphics: ng.NeoGeoGraphics) -> np.ndarray:
    return ~graphics.sprites.reshape(len(graphics.sprites), -1).any(axis=1)


def shown_slots(entry: ng.SpriteEntry, zoomy: np.ndarray | None) -> list[int]:
    """SCB1 slots a column actually shows. Full-size columns of up to 32 tiles show slots 0..rows-1 (also the
    part outside the screen, so objects stay whole); shrunk or full-mode (> 32 rows) columns show only the
    slots the zoom table maps to the visible lines, the others hold unused data."""
    rows = min(entry.rows, MAX_SLOTS)
    if entry.zoom_y == 0xFF and entry.rows <= 0x20 or zoomy is None:
        return list(range(rows))
    slots = set()
    for scanline in range(ng.FIRST_LINE, ng.LAST_LINE + 1):
        if ng.sprite_covers_line(entry, scanline):
            slots.add(ng.sprite_line_source(entry, scanline, zoomy)[0])
    return sorted(slots)


def frame_columns(frame: ng.NeoGeoFrame, empty: np.ndarray, zoomy: np.ndarray | None = None) -> list[Column]:
    """Visible sprite columns of a frame with their tiles (auto-animation applied), in sprite order."""
    vram = np.asarray(frame.vram, dtype=np.uint16)
    scb1 = vram[ng.SCB1:ng.SCB1 + ng.MAX_SPRITES * 64].astype(np.int64).reshape(ng.MAX_SPRITES, 32, 2)
    codes = ((scb1[:, :, 1] << 12) & 0xF0000) | scb1[:, :, 0]
    attrs = scb1[:, :, 1]
    if not frame.animation_disabled:
        counter = frame.animation_counter
        eight = (attrs & 0x8) != 0
        four = ((attrs & 0x4) != 0) & ~eight
        codes = np.where(eight, (codes & ~0x7) | (counter & 0x7), codes)
        codes = np.where(four, (codes & ~0x3) | (counter & 0x3), codes)
    codes %= len(empty)
    columns = []
    for entry in ng.sprite_entries(vram):
        # zoom_x 0 = 1 pixel wide: leftover VRAM drawn during the BIOS boot (mslug frames 104-204), never graphics
        if not entry.rows or entry.zoom_x == 0:
            continue
        rows = min(entry.rows, MAX_SLOTS)
        top = _signed((entry.y - ng.FIRST_LINE) & 0x1FF, 0x180)
        left = _signed(entry.x, 0x1F0 + 1)
        height = max(1, round(rows * 16 * (entry.zoom_y + 1) / 256))
        if top >= ng.SCREEN_HEIGHT or top + height <= 0 or left >= ng.SCREEN_WIDTH or left + entry.zoom_x + 1 <= 0:
            continue
        shown = set(shown_slots(entry, zoomy))
        tiles = []
        for slot in range(rows):
            if slot not in shown:
                tiles.append(None)
                continue
            code = int(codes[entry.number, slot])
            if empty[code]:
                tiles.append(None)
                continue
            attr = int(attrs[entry.number, slot])
            tiles.append((code, attr >> 8, bool(attr & 1), bool(attr & 2)))
        if all(tile is None for tile in tiles):
            continue
        columns.append(Column(entry.number, left, top, rows, entry.zoom_x, entry.zoom_y, tuple(tiles),
                              entry.y, entry.rows))
    return columns


def light_columns(vram: np.ndarray) -> list[Column]:
    """Visible columns without their tiles (position and size only): for the scenery layer statistics."""
    columns = []
    for entry in ng.sprite_entries(vram):
        if not entry.rows or entry.zoom_x == 0:
            continue
        rows = min(entry.rows, MAX_SLOTS)
        top = _signed((entry.y - ng.FIRST_LINE) & 0x1FF, 0x180)
        left = _signed(entry.x, 0x1F0 + 1)
        height = max(1, round(rows * 16 * (entry.zoom_y + 1) / 256))
        if top >= ng.SCREEN_HEIGHT or top + height <= 0 or left >= ng.SCREEN_WIDTH or left + entry.zoom_x + 1 <= 0:
            continue
        columns.append(Column(entry.number, left, top, rows, entry.zoom_x, entry.zoom_y, (), entry.y, entry.rows))
    return columns


def _adjacent(left: Column, right: Column) -> bool:
    return right.number == left.number + 1 and right.raw_y == left.raw_y and right.raw_rows == left.raw_rows \
        and right.x == left.x + left.width


def layer_run_phases(columns: list, min_rows: int) -> dict:
    """{layer (sprite-space top, height): set of x phases (x mod column width)} of the runs of SCENERY_MIN_RUN
    adjacent consecutive columns of at least `min_rows` tiles in this frame."""
    layers: dict = {}
    run = []
    for column in list(columns) + [None]:
        if column is not None and column.rows >= min_rows and run and _adjacent(run[-1], column):
            run.append(column)
            continue
        if len(run) >= SCENERY_MIN_RUN:
            layers.setdefault((run[0].raw_y, run[0].raw_rows), set()).add(run[0].x % run[0].width)
        run = [column] if column is not None and column.rows >= min_rows else []
    return layers


def layer_runs(columns: list, min_rows: int) -> set:
    """Layers (sprite-space top, height) with a run of SCENERY_MIN_RUN adjacent consecutive columns of at least
    `min_rows` tiles in this frame."""
    return set(layer_run_phases(columns, min_rows))


def split_scenery(columns: list[Column], stable_layers: set | None = None) -> tuple[list[Column], list[Column]]:
    """(scenery columns, object columns) of one frame.

    With `stable_layers` (layers that keep a run of adjacent columns at the same height for a long time, see
    `stable_scenery_layers`) low parallax strips count too (Metal Slug mission 2: 5-, 8-, 12- and 13-tile layers
    at fixed heights); without it only this frame's runs of tall columns (>= SCENERY_MIN_ROWS) are used."""
    if stable_layers is None:
        layers, min_rows = layer_runs(columns, SCENERY_MIN_ROWS), SCENERY_MIN_ROWS
        scenery = [c for c in columns if c.rows >= min_rows and (c.raw_y, c.raw_rows) in layers]
    else:
        # a stable layer counts in this frame only where it has a run, and only for columns on the run's 16-pixel
        # grid: scenery scrolls as a block, while soldiers walking at the same height rarely share the phase
        phases = layer_run_phases(columns, STABLE_MIN_ROWS)
        scenery = [
            c for c in columns
            if c.rows >= STABLE_MIN_ROWS and (c.raw_y, c.raw_rows) in stable_layers
            and c.x % c.width in phases.get((c.raw_y, c.raw_rows), ())
        ]
    chosen = {c.number for c in scenery}
    return scenery, [c for c in columns if c.number not in chosen]


def stable_scenery_layers(layer_frames: Counter, step_frames: int) -> set:
    """Layers whose runs were seen for at least STABLE_LAYER_SECONDS of game time (step_frames = game frames
    between two analysed VRAM frames)."""
    needed = max(1, (60 * STABLE_LAYER_SECONDS) // max(1, step_frames))
    return {layer for layer, count in layer_frames.items() if count >= needed}


def _touch(a: Column, b: Column) -> bool:
    return (a.x - TOUCH_GAP <= b.x + b.width and b.x - TOUCH_GAP <= a.x + a.width
            and a.y - TOUCH_GAP <= b.y + b.height and b.y - TOUCH_GAP <= a.y + a.height)


class ColumnMasks:
    """Opaque-pixel masks of full-size columns (cached per tile list) and pixel-contact tests between columns."""

    def __init__(self, graphics: ng.NeoGeoGraphics, gap: int = PIXEL_GAP):
        self.opaque = graphics.sprites != 0
        self.gap = gap
        self.masks: dict = {}
        self.contacts: dict = {}

    def mask(self, tiles: tuple) -> np.ndarray:
        result = self.masks.get(tiles)
        if result is None:
            result = np.zeros((16 * len(tiles), 16), bool)
            for slot, tile in enumerate(tiles):
                if tile is None:
                    continue
                pixels = self.opaque[tile[0]]
                if tile[2]:
                    pixels = pixels[:, ::-1]
                if tile[3]:
                    pixels = pixels[::-1]
                result[16 * slot:16 * slot + 16] = pixels
            self.masks[tiles] = result
        return result

    def touch(self, a: Column, b: Column) -> bool:
        """True if the opaque pixels of the two columns (placed as on screen) are within `gap` pixels."""
        dx, dy = b.x - a.x, b.y - a.y
        key = (a.tiles, b.tiles, dx, dy)
        result = self.contacts.get(key)
        if result is None:
            mask_a, mask_b = self.mask(a.tiles), self.mask(b.tiles)
            g = self.gap
            left, top = min(0, dx) - g, min(0, dy) - g
            width = max(16, dx + 16) - left + g
            height = max(mask_a.shape[0], dy + mask_b.shape[0]) - top + g
            grown = np.zeros((height, width), bool)
            ys, xs = np.nonzero(mask_a)
            for oy in range(-g, g + 1):
                for ox in range(-g, g + 1):
                    grown[ys + oy - top, xs + ox - left] = True
            region = grown[dy - top:dy - top + mask_b.shape[0], dx - left:dx - left + 16]
            result = bool((region & mask_b).any())
            self.contacts[key] = result
        return result


def _pixel_components(group: list[Column], masks: ColumnMasks) -> list[list[Column]]:
    """Split a group into sets of columns whose pixels touch (union-find over column pairs)."""
    parent = list(range(len(group)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(group)):
        for j in range(i + 1, len(group)):
            if find(i) != find(j) and _touch(group[i], group[j]) and masks.touch(group[i], group[j]):
                parent[find(i)] = find(j)
    components: dict = {}
    for index, column in enumerate(group):
        components.setdefault(find(index), []).append(column)
    return sorted(components.values(), key=lambda members: members[0].number)


def reflections(columns: list[Column]) -> set[int]:
    """Sprite numbers of the columns that are only the reflection of another one (a character in the water): the same
    tiles with the same palette, turned upside down at the same x and shrunk vertically more than the original. The
    two halves of a symmetric object (a ball of fire) have the same zoom and are not reflections."""
    shrunk = [column for column in columns if column.zoom_y != 0xFF]
    if not shrunk:
        return set()
    places: dict = {}
    for column in columns:
        for tile in column.tiles:
            if tile is not None:
                places.setdefault(tile, []).append(column)
    found = set()
    for column in shrunk:
        tiles = [tile for tile in column.tiles if tile is not None]
        if tiles and all(
                any(other.zoom_y > column.zoom_y and other.zoom_x == column.zoom_x
                    and abs(other.x - column.x) <= REFLECTION_X_GAP
                    for other in places.get((code, palette, flip_x, not flip_y), ()))
                for code, palette, flip_x, flip_y in tiles):
            found.add(column.number)
    return found


def group_objects(columns: list[Column], masks: ColumnMasks | None = None) -> list[list[Column]]:
    """Objects: runs of consecutive sprite numbers sharing a palette whose screen boxes touch a previous member;
    with `masks`, full-size groups are then split where their pixels do not touch (several paratroopers flying
    side by side are consecutive sprites with one palette, but separate objects). Reflections are left out: the
    sprites before and after them count as consecutive."""
    mirrored = reflections(columns)
    groups: list[list[Column]] = []
    following = None            # the sprite number that continues the last group
    for column in columns:
        if column.number in mirrored:
            if column.number == following:
                following += 1
            continue
        current = groups[-1] if groups else None
        consecutive, following = column.number == following, column.number + 1
        if (current and consecutive
                and column.palettes & frozenset().union(*(member.palettes for member in current))
                and any(_touch(member, column) for member in current)):
            current.append(column)
        else:
            groups.append([column])
    if masks is None:
        return groups
    result = []
    for group in groups:
        full_size = all(column.zoom_x == 15 and column.zoom_y == 0xFF for column in group)
        result.extend(_pixel_components(group, masks) if full_size and len(group) > 1 else [group])
    return result


def layout_parts(group: list[Column]) -> list[tuple]:
    """Per column (x, y at full size from the top left tile, tiles without empty top/bottom slots, first slot)."""
    head = group[0]
    scale_x = 16 / (head.zoom_x + 1)
    scale_y = 256 / (head.zoom_y + 1)
    min_x = min(column.x for column in group)
    min_y = min(column.y for column in group)
    parts = []
    for column in group:
        tiles = list(column.tiles)
        first = next(index for index, tile in enumerate(tiles) if tile is not None)
        last = max(index for index, tile in enumerate(tiles) if tile is not None)
        parts.append((round((column.x - min_x) * scale_x), round((column.y - min_y) * scale_y) + 16 * first,
                      tuple(tiles[first:last + 1]), first))
    left = min(part[0] for part in parts)
    top = min(part[1] for part in parts)
    return [(x - left, y - top, tiles, first) for x, y, tiles, first in parts]


def pattern_layout(group: list[Column]) -> tuple:
    """Position-independent key: per column (x, y, tiles), see `layout_parts`."""
    return tuple(sorted(part[:3] for part in layout_parts(group)))


def pattern_palettes(layout: tuple) -> tuple:
    return tuple(sorted({tile[1] for _, _, tiles in layout for tile in tiles if tile is not None}))


def layout_size(layout: tuple) -> tuple[int, int]:
    """(width, height) in pixels of a pattern at full size."""
    return max(x for x, _, _ in layout) + 16, max(y + 16 * len(tiles) for _, y, tiles in layout)


def render_layout(layout: tuple, palette_words: dict[int, np.ndarray], graphics: ng.NeoGeoGraphics) -> np.ndarray:
    """(h, w) uint32 ARGB, pen 0 transparent."""
    width, height = layout_size(layout)
    image = np.zeros((height, width), np.uint32)
    colours: dict = {}
    for x, y, tiles in layout:
        for slot, tile in enumerate(tiles):
            if tile is None:
                continue
            code, palette, flip_x, flip_y = tile
            pixels = graphics.sprites[code]
            if flip_x:
                pixels = pixels[:, ::-1]
            if flip_y:
                pixels = pixels[::-1]
            argb = colours.get(palette)
            if argb is None:
                rgb = ng.palette_rgb(palette_words[palette]).astype(np.uint32)
                argb = colours[palette] = 0xFF000000 | (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]
                argb[0] = 0
            target = image[y + 16 * slot:y + 16 * slot + 16, x:x + 16]
            opaque = pixels != 0
            target[opaque] = argb[pixels][opaque]
    return image


@dataclass
class PatternRecord:
    layout: tuple
    first_seen: tuple                  # (session order, frame index)
    frames: int = 0
    colours: Counter = field(default_factory=Counter)
    colour_words: dict = field(default_factory=dict)
    _palettes: tuple | None = None

    def observe(self, palette_ram: np.ndarray) -> None:
        if self._palettes is None:
            self._palettes = pattern_palettes(self.layout)
        palettes = self._palettes
        words = {palette: palette_ram[palette * 16:palette * 16 + 16] for palette in palettes}
        key = b"".join(words[palette].tobytes() for palette in palettes)
        self.frames += 1
        self.colours[key] += 1
        if key not in self.colour_words:
            self.colour_words[key] = {palette: np.array(value) for palette, value in words.items()}

    def main_colour(self) -> dict:
        return self.colour_words[self.colours.most_common(1)[0][0]]

    def merge(self, other: "PatternRecord") -> None:
        self.frames += other.frames
        self.colours.update(other.colours)
        for key, words in other.colour_words.items():
            self.colour_words.setdefault(key, words)
        self.first_seen = min(self.first_seen, other.first_seen)


def level_order(level) -> tuple:
    """Levels first (1, 2, ...), then the attract mode, then unknown: a sprite seen both in the demo and in a level
    belongs to the level."""
    return (level is None, level == ATTRACT_LEVEL, level or 0)


def keep_lowest_level(collections: dict) -> None:
    """Keep every object / scenery pattern only in the lowest level where it was seen (as the CPS-2 sheets do),
    merging its observations; unknown level (None) comes last."""
    seen: dict = {"objects": {}, "scenery": {}}
    for level in sorted(collections, key=level_order):
        collection = collections[level]
        for kind in ("objects", "scenery"):
            records = getattr(collection, kind)
            for key in list(records):
                first = seen[kind].get(key)
                if first is None:
                    seen[kind][key] = records[key]
                else:
                    first.merge(records.pop(key))


def drop_contained(records: dict) -> int:
    """Remove patterns whose columns all appear, at the same relative positions, inside a larger pattern of the
    same collection (Metal Slug huts and trees scrolling in: only the visible columns are captured, so every scroll
    step gave another partial copy). The larger pattern takes over the counts. Returns how many were removed."""
    index: dict = {}
    for key in records:
        for x, y, tiles in key:
            index.setdefault(tiles, []).append((key, x, y))
    parts = {key: set(key) for key in records}
    removed = 0
    for key in sorted(records, key=len):
        if key not in records:
            continue
        x0, y0, tiles0 = min(key, key=lambda part: len(index[part[2]]))     # rarest column: fewest candidates
        for other, other_x, other_y in index[tiles0]:
            if other not in records or len(other) <= len(key):
                continue
            dx, dy = other_x - x0, other_y - y0
            if all((x + dx, y + dy, tiles) in parts[other] for x, y, tiles in key):
                kept = records[other]
                kept.frames += records[key].frames
                kept.first_seen = min(kept.first_seen, records[key].first_seen)
                del records[key]
                removed += 1
                break
    return removed


def unique_images(records: list, graphics, discarded: set = frozenset()) -> list[tuple]:
    """[(record, image)] with identical renderings merged into the most observed record (different tile codes or
    palette indexes can give the same picture). `discarded`: layouts left out, with the pictures identical to them."""
    by_image: dict = {}
    left_out: set = set()
    for record in records:
        image = render_layout(record.layout, record.main_colour(), graphics)
        key = (image.shape, image.tobytes())
        if record.layout in discarded:
            left_out.add(key)
        kept = by_image.get(key)
        if kept is None:
            by_image[key] = [record, image]
        else:
            winner, loser = (record, kept[0]) if record.frames > kept[0].frames else (kept[0], record)
            # counts only: the loser's colours belong to other palette indexes
            winner.frames += loser.frames
            winner.first_seen = min(winner.first_seen, loser.first_seen)
            kept[0] = winner
    return sorted(((record, image) for key, (record, image) in by_image.items() if key not in left_out),
                  key=lambda item: item[0].first_seen)


@dataclass
class LevelCollection:
    objects: dict = field(default_factory=dict)        # layout -> PatternRecord
    scenery: dict = field(default_factory=dict)        # (layer, tiles) -> PatternRecord
    frames: int = 0
    discarded: set = field(default_factory=set)        # layouts of `objects` that the corrections leave out


@dataclass
class ScannedFrame:
    order: int              # session
    index: int              # frame
    objects: list           # neogeo_fixes.Placed, in drawing order
    scenery: list           # (layer, tiles) of each column


@dataclass
class Scan:
    """What the saved VRAM frames hold, before levels and corrections."""
    frames: list
    observed: set           # tile codes


def placed_object(group: list[Column], layouts: dict) -> Placed:
    """`layouts`: the layouts met so far, to keep one copy of each."""
    layout = pattern_layout(group)
    left = min(column.x for column in group)
    tops = []
    for column in group:
        first = next(slot for slot, tile in enumerate(column.tiles) if tile is not None)
        tops.append(column.y + round(16 * first * (column.zoom_y + 1) / 256))
    return Placed(layouts.setdefault(layout, layout), left, min(tops),
                  all(column.zoom_x == 15 and column.zoom_y == 0xFF for column in group))


def collect(sessions: list, graphics: ng.NeoGeoGraphics, sample_every: int = 1,
            levels_by_session: list | None = None, log=print,
            modes_by_session: list | None = None) -> tuple[dict, set]:
    """Scan the saved VRAM frames of the sessions; returns ({level: LevelCollection}, observed tile codes)."""
    scan = scan_sessions(sessions, graphics, sample_every, log)
    return collect_scan(scan, sessions, levels_by_session, modes_by_session), scan.observed


def collect_scan(scan: Scan, sessions: list, levels_by_session: list | None = None,
                 modes_by_session: list | None = None, fixer=None, index_builder=None) -> dict:
    """{level: LevelCollection} of a scan. `fixer` (neogeo_fixes.NeoGeoFixer) corrects the objects, `index_builder`
    (neogeo_fixes.NeoGeoIndexBuilder) takes note of them."""
    from .progress import ProgressReporter

    states = [ng.NeoGeoSessionFrames(session) for session in sessions]
    collections: dict = {}
    progress = ProgressReporter(len(scan.frames), tr("Sprites: frames"))
    for frame in scan.frames:
        progress.advance()
        order, index = frame.order, frame.index
        levels = levels_by_session[order] if levels_by_session else None
        level = int(levels[index]) if levels is not None and index < len(levels) else None
        modes = modes_by_session[order] if modes_by_session else None
        if modes is not None and index < len(modes) and int(modes[index]) != BIOS_MODE_GAME:
            level = ATTRACT_LEVEL     # title, demo, intro: the game's level byte means nothing there
        collection = collections.setdefault(level, LevelCollection())
        collection.frames += 1
        palette_ram = states[order].active_palette(index)
        objects = fixer.apply(frame.objects) if fixer is not None else frame.objects
        for placed in objects:
            record = collection.objects.get(placed.layout)
            if record is None:
                record = collection.objects[placed.layout] = PatternRecord(placed.layout, (order, index))
            record.observe(palette_ram)
        if index_builder is not None and objects:
            index_builder.add_placed(order, index, objects)
        for key in frame.scenery:
            record = collection.scenery.get(key)
            if record is None:
                record = collection.scenery[key] = PatternRecord(((0, 0, key[1]),), (order, index))
            record.observe(palette_ram)
    return collections


def scan_sessions(sessions: list, graphics: ng.NeoGeoGraphics, sample_every: int = 1, log=print) -> Scan:
    """The objects and the scenery columns of every saved VRAM frame."""
    empty = empty_tile_mask(graphics)
    masks = ColumnMasks(graphics)
    scan = Scan([], set())
    layouts: dict = {}
    strips: dict = {}
    from .progress import ProgressReporter

    plans = []
    for session in sessions:
        frames = ng.NeoGeoSessionFrames(session)
        indexes = list(frames.vram.frame_indexes()) if hasattr(frames.vram, "frame_indexes") \
            else list(range(len(frames.vram)))
        plans.append((session, frames, indexes[::max(1, sample_every)]))
    total = sum(len(indexes) for _, _, indexes in plans)
    # pass 1 (cheap, no tiles): how long each layer keeps a run of adjacent columns, per session
    layers_progress = ProgressReporter(total, tr("Background layers: frames"))
    stable_by_session = []
    for session, frames, indexes in plans:
        layer_frames: Counter = Counter()
        for index in indexes:
            layers_progress.advance()
            if frames.has(index) and int(frames.values[ng.ITEM_FIXED_LAYER_SOURCE][index]):
                layer_frames.update(layer_runs(light_columns(np.asarray(frames.vram[index]).view("<u2")),
                                               STABLE_MIN_ROWS))
        step = indexes[1] - indexes[0] if len(indexes) > 1 else 1
        stable_by_session.append(stable_scenery_layers(layer_frames, step))
        log(tr("{session}: {count} stable background layers").format(
            session=session.path.name, count=len(stable_by_session[-1])))
    frames_progress = ProgressReporter(total, tr("Sprite analysis: frames"))
    for order, (session, frames, indexes) in enumerate(plans):
        stable = stable_by_session[order]
        for index in indexes:
            frames_progress.advance()
            if not frames.has(index):
                continue
            frame = frames.frame(index)
            if frame.fixed_layer_source == 0:
                # BIOS screens (boot, memory test): the VRAM holds leftover data, not game graphics
                continue
            columns = frame_columns(frame, empty, graphics.zoomy)
            scenery, objects = split_scenery(columns, stable)
            for column in columns:
                scan.observed.update(tile[0] for tile in column.tiles if tile is not None)
            keys = [((column.raw_y, column.raw_rows), column.tiles) for column in scenery]
            scan.frames.append(ScannedFrame(
                order, index, [placed_object(group, layouts) for group in group_objects(objects, masks)],
                [strips.setdefault(key, key) for key in keys]))
    return scan


def objects_sheets(collection: LevelCollection, graphics, title: str, scale: int,
                   legend_extra: list[str], numbers: dict | None = None) -> list[tuple[str, object]]:
    """[(file name, Sheet)]: one sheet per size class (sheet_sprites_small/medium/large.png), so that each sheet
    has a single panel and can be split into pages. `numbers`: layout -> object of the sheet index."""
    from .layout import Cell, Panel, Sheet

    records = unique_images(list(collection.objects.values()), graphics, collection.discarded)
    classes: dict = {name: [] for _, name, _ in SIZE_CLASSES}
    for record, image in records:
        side = max(image.shape)
        for limit, name, _ in SIZE_CLASSES:
            if limit is None or side <= limit:
                classes[name].append((record, image))
                break
    result = []
    for limit, name, cols in SIZE_CLASSES:
        group = classes[name]
        if not group:
            continue
        cells = [Cell(image, ref=numbers[record.layout] if numbers else None) for record, image in group]
        widest = max(image.shape[1] for _, image in group)
        cols = max(1, min(cols, MAX_ROW_WIDTH // widest))
        rows = (len(cells) + cols - 1) // cols
        size = f"up to {limit} px" if limit else f"over {SIZE_CLASSES[-2][0]} px"
        panel = Panel(cells, cols, 16, 16, title=f"{title}: {len(group)} {name} objects ({size})",
                      row_labels=[f"{row * cols:04X}" for row in range(rows)], variable_cells=True)
        result.append((f"sheet_sprites_{name}.png", Sheet([panel], legend=[
            f"One cell = one distinct object (run of consecutive sprite columns sharing a palette), full size, in "
            f"order of first appearance ({len(records)} objects in all sizes).",
            "Colour = most frequent observed palette content; shrunk sprites are shown unshrunk.",
            *legend_extra,
        ], scale=scale)))
    return result


def scenery_sheets(collection: LevelCollection, graphics, title: str, scale: int) -> list[tuple[str, object]]:
    """[(file name, Sheet)]: one sheet per scenery layer (sheet_scenery_layerN.png)."""
    from .layout import Cell, Panel, Sheet

    layers: dict = {}
    for (layer, _tiles), record in collection.scenery.items():
        layers.setdefault(layer, []).append(record)
    result = []
    ordered = sorted(layers.items(), key=lambda item: min(record.first_seen for record in item[1]))
    for number, (layer, records) in enumerate(ordered, start=1):
        records.sort(key=lambda record: record.first_seen)
        cells = [Cell(render_layout(record.layout, record.main_colour(), graphics)) for record in records]
        rows = (len(cells) + SCENERY_SHEET_COLUMNS - 1) // SCENERY_SHEET_COLUMNS
        top = _signed((layer[0] - ng.FIRST_LINE) & 0x1FF, 0x180)
        tiles = min(layer[1], MAX_SLOTS)
        panel = Panel(
            cells, SCENERY_SHEET_COLUMNS, 16, 16 * tiles,
            title=f"{title}: scenery layer {number} (top line {top}, {tiles} tiles), {len(records)} columns",
            row_labels=[f"{row * SCENERY_SHEET_COLUMNS:04X}" for row in range(rows)], variable_cells=True)
        result.append((f"sheet_scenery_layer{number}.png", Sheet([panel], legend=[
            "Scenery = rows of tall sprite columns at the same height; one cell = one distinct column (a vertical "
            "slice of the level), in order of first appearance.",
            "Reading a layer left to right follows the scroll; slices shown again with other colours or animated "
            "tiles repeat.",
        ], scale=scale)))
    return result
