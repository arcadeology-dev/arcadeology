"""Mega Drive sprite and background sheets from captured sessions (VDP state of the saved frames).

The graphics live in the 64 KB VRAM, rewritten by the game as it needs them: an object is identified by its
pixels (palette line + pen of every pixel), never by a tile number, and its colours by the CRAM content of the
palette lines it uses.

- objects: the sprites of a frame (link list) grouped when they share a palette line, touch and use one block of
  VRAM tiles (`same_object`), drawn whole (also the parts outside the screen), the first sprite of the list on top;
- planes: the distinct 8x8 tiles shown on screen by plane A, plane B and the window, with their palette line.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .boards import sega_megadrive as md
from .i18n import tr

TOUCH_GAP = 2            # pixels between two sprites' boxes that still count as touching
SIZE_CLASSES = ((64, "small", 24), (128, "medium", 12), (None, "large", 5))
MAX_ROW_WIDTH = 1600     # unscaled pixels: wide objects get fewer columns
TILE_SHEET_COLUMNS = 32
PLANES = (("plane_a", "plane A"), ("plane_b", "plane B"), ("window", "window"))
ATTRACT_LEVEL = 0
BLANK_TILE = bytes(32)


@dataclass
class PatternRecord:
    """A distinct picture (pens = palette line * 16 + pen) and the colours it was seen with."""
    pens: np.ndarray
    first_seen: tuple                     # (session order, frame index)
    frames: int = 0
    colours: Counter = field(default_factory=Counter)
    colour_rgb: dict = field(default_factory=dict)
    pattern: tuple | None = None          # megadrive_fixes.group_pattern and group_pose of the first object seen
    pose: tuple | None = None

    def observe(self, cram_rgb: np.ndarray, lines: tuple, line_bytes: list | None = None) -> None:
        """Count one frame with these colours; `line_bytes` (the 4 lines' colours as bytes, computed once per
        frame) saves the conversion."""
        if line_bytes is None:
            line_bytes = [cram_rgb[line * 16:line * 16 + 16].tobytes() for line in range(4)]
        key = b"".join(line_bytes[line] for line in lines)
        self.frames += 1
        self.colours[key] += 1
        if key not in self.colour_rgb:
            self.colour_rgb[key] = {line: np.array(cram_rgb[line * 16:line * 16 + 16]) for line in lines}

    def merge(self, other: "PatternRecord") -> None:
        self.frames += other.frames
        self.colours.update(other.colours)
        for key, value in other.colour_rgb.items():
            self.colour_rgb.setdefault(key, value)
        self.first_seen = min(self.first_seen, other.first_seen)

    def image(self) -> np.ndarray:
        """(h, w) uint32 ARGB picture with the most frequent colours; pen 0 is transparent."""
        colours = self.colour_rgb[self.colours.most_common(1)[0][0]]
        table = np.zeros(64, np.uint32)
        for line, rgb in colours.items():
            rgb = rgb.astype(np.uint32)
            table[line * 16:line * 16 + 16] = 0xFF000000 | (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]
        return np.where(self.pens % 16 != 0, table[self.pens], 0).astype(np.uint32)


def pens_key(pens: np.ndarray) -> tuple:
    return pens.shape, pens.tobytes()


def palette_lines(pens: np.ndarray) -> tuple:
    used = np.unique(pens[pens % 16 != 0] // 16)
    return tuple(int(line) for line in used)


# ------------------------------------------------------------------------------------------------- objects
def visible_sprites(frame: md.MegaDriveFrame) -> list[md.Sprite]:
    width, height = frame.width, frame.height
    return [sprite for sprite in md.sprite_list(frame)
            if sprite.x < width and sprite.x + sprite.cells_w * 8 > 0
            and sprite.y < height and sprite.y + sprite.cells_h * 8 > 0]


def opaque_box(sprite: md.Sprite, image: np.ndarray) -> tuple | None:
    """Screen box (left, top, right, bottom) of a sprite's opaque pixels, None if it has none."""
    rows = np.nonzero(image.any(axis=1))[0]
    columns = np.nonzero(image.any(axis=0))[0]
    if not len(rows):
        return None
    return (sprite.x + columns[0], sprite.y + rows[0], sprite.x + columns[-1] + 1, sprite.y + rows[-1] + 1)


def _touch(a: tuple, b: tuple) -> bool:
    return (a[0] - TOUCH_GAP <= b[2] and b[0] - TOUCH_GAP <= a[2]
            and a[1] - TOUCH_GAP <= b[3] and b[1] - TOUCH_GAP <= a[3])


def same_object(a: md.Sprite, b: md.Sprite) -> bool:
    """Whether two consecutive, touching sprites of the same palette line are parts of one object. A game loads an
    object's graphics as one block of VRAM, so its parts use consecutive tiles (the torso's tiles, then the legs');
    copies of one sprite (a ring of sparkles, a cluster of bubbles) share the tile; a row of text uses scattered
    font tiles but letters of the same size side by side on one line. A shot, a gem or a rock next to the hero
    uses a block of its own and stays apart. Parts fit together (stacked, overlapping for at least half of the
    narrower one, or side by side on the same top or bottom line), while two enemies whose frames were loaded one
    after the other stand staggered."""
    if b.tile == a.tile + a.cells_w * a.cells_h or a.tile == b.tile + b.cells_w * b.cells_h:
        overlap_x = min(a.x + a.cells_w * 8, b.x + b.cells_w * 8) - max(a.x, b.x)
        return (overlap_x * 2 >= min(a.cells_w, b.cells_w) * 8
                or a.y == b.y or a.y + a.cells_h * 8 == b.y + b.cells_h * 8)
    if a.tile == b.tile:
        return True
    return ((a.cells_w, a.cells_h) == (b.cells_w, b.cells_h) and a.y == b.y
            and abs(a.x - b.x) == a.cells_w * 8)


# How the sprites of one object are recognised (profile graphics_options.object_grouping):
#   "vram_block" (default): consecutive touching sprites of one palette line that also belong together
#                (`same_object`: one block of VRAM tiles...). Gods: the hero stays apart from gems and bubbles.
#   "contact":   consecutive touching sprites of one palette line. Gunstar Heroes builds its jointed enemies from
#                single sprites whose tiles lie in different places of the VRAM (head, body, each ball).
#   "owner":     touching sprites written by the same game object (capture with the profile's sprite_owner): two
#                soldiers that touch stay apart. Sprites of unknown owner, and sessions without the data, use "contact".
GROUPING_VRAM_BLOCK = "vram_block"
GROUPING_CONTACT = "contact"
GROUPING_OWNER = "owner"
GROUPINGS = (GROUPING_VRAM_BLOCK, GROUPING_CONTACT, GROUPING_OWNER)
OWNER_LEGEND = "game object, read from the RAM"


def profile_grouping(setname: str) -> str:
    """The object grouping of a game: its profile (local, then community) or the default."""
    from .game_data import load_game_profiles

    try:
        profile = load_game_profiles().get(setname) or {}
    except (OSError, ValueError):
        profile = {}
    value = (profile.get("graphics_options") or {}).get("object_grouping") or GROUPING_VRAM_BLOCK
    if value not in GROUPINGS:
        raise ValueError(tr("Unknown object grouping {value!r} in the profile of {setname}: use {choices}").format(
            value=value, setname=setname, choices=", ".join(GROUPINGS)))
    return value


def group_sprites(sprites: list[md.Sprite], tiles: np.ndarray, images: dict,
                  grouping: str = GROUPING_VRAM_BLOCK, owners: np.ndarray | None = None) -> list[list[md.Sprite]]:
    """Sprites of one object: games put an object's sprites one after the other in the link list, so a group is a
    run of consecutive sprites with the same palette line whose opaque pixels touch and, with the default
    grouping, that belong together (`same_object`): sprites that only touch an unrelated one (a shot, a gem next
    to the hero) stay apart."""
    if grouping == GROUPING_OWNER and owners is not None:
        return _group_by_owner(sprites, tiles, images, owners)
    contact = grouping in (GROUPING_CONTACT, GROUPING_OWNER)
    groups: list[list[md.Sprite]] = []
    previous = None
    for sprite in sprites:
        image = images.get(sprite.index)
        if image is None:
            image = images[sprite.index] = md.sprite_pixels(sprite, tiles)
        box = opaque_box(sprite, image)
        if box is None:
            previous = None
            continue
        if previous is not None and groups and groups[-1][-1].palette == sprite.palette \
                and any(_touch(box, other) and (contact or same_object(part, sprite))
                        for part, other in zip(groups[-1], previous)):
            groups[-1].append(sprite)
            previous.append(box)
        else:
            groups.append([sprite])
            previous = [box]
    return groups


def _group_by_owner(sprites: list[md.Sprite], tiles: np.ndarray, images: dict,
                    owners: np.ndarray) -> list[list[md.Sprite]]:
    """Sprites of one game object whose opaque pixels touch (directly or through other sprites of the object): a
    game object may also draw things far from it (the hero and an icon at the other end of the screen, a menu and
    all its texts). Groups in the order of their first sprite in the list; sprites of unknown owner are grouped by
    contact among themselves; sprites without opaque pixels are left out."""
    by_owner: dict = {}
    unknown: list[md.Sprite] = []
    for sprite in sprites:
        owner = int(owners[sprite.index]) if sprite.index < len(owners) else 0
        if not owner:
            unknown.append(sprite)
            continue
        image = images.get(sprite.index)
        if image is None:
            image = images[sprite.index] = md.sprite_pixels(sprite, tiles)
        box = opaque_box(sprite, image)
        if box is not None:
            by_owner.setdefault(owner, []).append((sprite, box))
    groups: list[list[md.Sprite]] = []
    for members in by_owner.values():
        # connected components of the "touch" relation
        component = list(range(len(members)))

        def root(i):
            while component[i] != i:
                component[i] = component[component[i]]
                i = component[i]
            return i

        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                if _touch(members[i][1], members[j][1]):
                    component[root(j)] = root(i)
        parts: dict = {}
        for i, (sprite, _) in enumerate(members):
            parts.setdefault(root(i), []).append(sprite)
        groups.extend(parts.values())
    position = {id(sprite): order for order, sprite in enumerate(sprites)}
    groups.sort(key=lambda group: position[id(group[0])])
    return groups + group_sprites(unknown, tiles, images, GROUPING_CONTACT)


def group_pens(group: list[md.Sprite], tiles: np.ndarray, images: dict) -> np.ndarray:
    """Pens of a group drawn whole: the first sprite of the list on top; trimmed to its opaque pixels."""
    return placed_group_pens(group, tiles, images)[0]


def placed_group_pens(group: list[md.Sprite], tiles: np.ndarray, images: dict) -> tuple[np.ndarray, int, int]:
    """`group_pens` and the screen place (left, top) of its first pixel."""
    left = min(s.x for s in group)
    top = min(s.y for s in group)
    right = max(s.x + s.cells_w * 8 for s in group)
    bottom = max(s.y + s.cells_h * 8 for s in group)
    pens = np.zeros((bottom - top, right - left), np.int32)
    for sprite in reversed(group):
        image = images.get(sprite.index)
        if image is None:
            image = images[sprite.index] = md.sprite_pixels(sprite, tiles)
        y, x = sprite.y - top, sprite.x - left
        area = pens[y:y + image.shape[0], x:x + image.shape[1]]
        opaque = image != 0
        area[opaque] = sprite.palette * 16 + image[opaque]
    rows = np.nonzero((pens % 16 != 0).any(axis=1))[0]
    columns = np.nonzero((pens % 16 != 0).any(axis=0))[0]
    if not len(rows):
        return pens[:0, :0], left, top
    return pens[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1], left + int(columns[0]), top + int(rows[0])


# ------------------------------------------------------------------------------------------------- planes
def plane_entries(frame: md.MegaDriveFrame, plane: str) -> np.ndarray:
    """Distinct name table entries shown on screen by a plane (without the priority bit)."""
    vram = np.asarray(frame.vram, dtype=np.uint16)
    width, height = frame.width, frame.height
    ys = np.arange(height)
    xs = np.arange(width)
    window = md.window_area(frame)
    if plane == "window":
        if not window.any():
            return np.zeros(0, np.int32)
        base = ((frame.reg(3) & 0x3C) << 10) if frame.h40 else ((frame.reg(3) & 0x3E) << 10)
        cells_w = 64 if frame.h40 else 32
        entries = vram[(base >> 1) + (ys[:, None] >> 3) * cells_w + (xs[None, :] >> 3)][window]
    else:
        which = 0 if plane == "plane_a" else 1
        base = ((frame.reg(2) & 0x38) << 10) if which == 0 else ((frame.reg(4) & 0x07) << 13)
        cells_w, cells_h = frame.plane_cells
        mode = frame.reg(11)
        hscroll_base = (frame.reg(13) & 0x3F) << 10
        lines = {0: np.zeros_like(ys), 1: ys & 7, 2: ys & ~7, 3: ys}[mode & 3]
        hscroll = vram[(hscroll_base >> 1) + lines * 2 + which].astype(np.int32) & 0x3FF
        vsram = np.asarray(frame.vsram, dtype=np.uint16).astype(np.int32)
        if mode & 0x04:
            vscroll = vsram[np.minimum(xs // 16, 19) * 2 + which] & 0x3FF
        else:
            vscroll = np.full(width, vsram[which] & 0x3FF)
        px = (xs[None, :] - hscroll[:, None]) & (cells_w * 8 - 1)
        py = (ys[:, None] + vscroll[None, :]) & (cells_h * 8 - 1)
        entries = vram[(base >> 1) + (py >> 3) * cells_w + (px >> 3)]
        if which == 0:
            entries = entries[~window]
    return np.unique(entries.astype(np.int32) & 0x7FFF)      # palette line, flips, tile; not the priority


# ------------------------------------------------------------------------------------------------- collection
# A number that runs on the screen (a bonus counted down) would give one object for every value: a row of sprites that
# shows many pictures in one place with few different signs. Words take turns in one place too, but a few of them.
COUNTER_SPRITES = 3         # at least
COUNTER_PICTURES = 16       # at least (Gods: 298 for its bonus, at most 12 for any text)
COUNTER_SIGNS = 20          # at most: ten digits, the blank and what else the game leaves there


class Counters:
    """Finds the numbers that run on the screen, to keep one picture of each."""

    def __init__(self):
        self.places: dict = {}          # row of sprites on the screen -> {pens key: its signs}
        self.frames: Counter = Counter()        # pens key -> frames where it was such a row

    def add(self, group: list[md.Sprite], images: dict, key: tuple) -> None:
        first = group[0]
        if len(group) < COUNTER_SPRITES or any(
                (sprite.y, sprite.cells_w, sprite.cells_h) != (first.y, first.cells_w, first.cells_h) for sprite in group):
            return
        place = (first.y, first.cells_w, first.cells_h, first.palette, tuple(sprite.x for sprite in group))
        self.frames[key] += 1
        pictures = self.places.setdefault(place, {})
        if key not in pictures:
            pictures[key] = frozenset(images[sprite.index].tobytes() for sprite in group)

    def drop(self, collections: dict) -> int:
        """Leave one picture of every running number (the one with the most different signs); returns how many went."""
        removed = 0
        for pictures in self.places.values():
            if len(pictures) < COUNTER_PICTURES or len(frozenset().union(*pictures.values())) > COUNTER_SIGNS:
                continue
            found = [(collection.objects, key) for collection in collections.values()
                     for key in pictures if key in collection.objects]
            if not found:
                continue
            _, kept = max(found, key=lambda item: (len(pictures[item[1]]),
                                                   [-value for value in item[0][item[1]].first_seen]))
            for objects, key in found:
                # a picture seen elsewhere too is not only a value of the counter
                if key != kept and self.frames[key] >= objects[key].frames:
                    del objects[key]
                    removed += 1
        return removed


@dataclass
class LevelCollection:
    objects: dict = field(default_factory=dict)          # pens key -> PatternRecord
    planes: dict = field(default_factory=dict)           # plane -> {pens key -> PatternRecord}
    frames: int = 0
    discarded: set = field(default_factory=set)          # keys of the objects left out of the sheets


def collect(sessions: list, sample_every: int = 1, levels_by_session: list | None = None,
            grouping: str = GROUPING_VRAM_BLOCK, codes=None, fixer=None, index_builder=None,
            planes: bool = True, counters: Counters | None = None) -> dict:
    """Scan the saved frames of the sessions; returns {level: LevelCollection}. `codes`, `fixer`, `index_builder`
    (megadrive_fixes): the corrections of the sprites and what their windows need; `planes` False: sprites only; `counters` receives the rows
    of sprites."""
    from . import megadrive_fixes as fixes
    from .progress import ProgressReporter

    plans = []
    for session in sessions:
        frames = md.MegaDriveSessionFrames(session)
        vram = frames.items[md.ITEM_VRAM]
        indexes = list(vram.frame_indexes()) if hasattr(vram, "frame_indexes") else list(range(len(vram)))
        plans.append((session, frames, indexes[::max(1, sample_every)]))
    progress = ProgressReporter(sum(len(indexes) for _, _, indexes in plans), tr("Sprite analysis: frames"))
    collections: dict = {}
    tile_cache: dict = {}         # (level, plane) -> {(raw tile bytes, line and flips): record or False if blank}
    for order, (session, frames, indexes) in enumerate(plans):
        levels = levels_by_session[order] if levels_by_session else None
        for index in indexes:
            progress.advance()
            if not frames.has(index):
                continue
            frame = frames.frame(index)
            if not frame.display_enabled:
                continue
            level = int(levels[index]) if levels is not None and index < len(levels) else None
            collection = collections.setdefault(level, LevelCollection())
            collection.frames += 1
            tiles = md.decode_tiles(frame.vram)
            rgb = md.cram_rgb(frame.cram)
            line_bytes = [rgb[line * 16:line * 16 + 16].tobytes() for line in range(4)]
            vram = np.asarray(frame.vram, dtype=np.uint16)
            images: dict = {}
            sprites = visible_sprites(frame)
            groups = group_sprites(sprites, tiles, images, grouping, frames.owners(index))
            patterns = None
            if codes is not None:
                places = {sprite.index: place for place, sprite in enumerate(sprites)}
                entries = [codes.entries(group, places, vram) for group in groups]
                if fixer is not None:
                    entries = fixer.apply(entries)
                groups = [fixes.entry_sprites(group) for group in entries]
                patterns = [fixes.group_pattern(group) for group in entries]
                if index_builder is not None:
                    index_builder.add_frame(order, index, index,
                                            [(pattern, group, 0) for pattern, group in zip(patterns, entries)])
            for number, group in enumerate(groups):
                pens = group_pens(group, tiles, images)
                if not pens.size:
                    continue
                key = pens_key(pens)
                record = collection.objects.get(key)
                if record is None:
                    record = collection.objects[key] = PatternRecord(pens.copy(), (order, index))
                    if patterns is not None:
                        record.pattern, record.pose = patterns[number], fixes.group_pose(entries[number])
                record.observe(rgb, palette_lines(pens), line_bytes)
                if counters is not None:
                    counters.add(group, images, key)
            for plane, _label in PLANES if planes else ():
                records = collection.planes.setdefault(plane, {})
                cache = tile_cache.setdefault((level, plane), {})
                for entry in plane_entries(frame, plane).tolist():
                    raw = vram[(entry & 0x07FF) * 16:(entry & 0x07FF) * 16 + 16].tobytes()
                    # the same tile data with the same palette line and flips: the record is already known
                    cached = cache.get((raw, entry & 0x7800))
                    if cached is None:
                        if raw == BLANK_TILE:
                            cache[(raw, entry & 0x7800)] = False
                            continue
                        pixels = tiles[entry & 0x07FF]
                        if entry & 0x0800:
                            pixels = pixels[:, ::-1]
                        if entry & 0x1000:
                            pixels = pixels[::-1, :]
                        line = (entry >> 13) & 3
                        pens = np.where(pixels != 0, line * 16 + pixels, 0).astype(np.int32)
                        # a tile shown flipped is the same tile: keep the first orientation seen
                        key = min(pens_key(pens), pens_key(pens[:, ::-1]), pens_key(pens[::-1, :]),
                                  pens_key(pens[::-1, ::-1]))
                        record = records.get(key)
                        if record is None:
                            record = records[key] = PatternRecord(pens, (order, index))
                        cached = cache[(raw, entry & 0x7800)] = record
                    if cached is False:
                        continue
                    cached.observe(rgb, ((entry >> 13) & 3,), line_bytes)
    return collections


def level_order(level) -> tuple:
    return (level is None, level == ATTRACT_LEVEL, level or 0)


def keep_lowest_level(collections: dict) -> None:
    """Every pattern only in the lowest level where it was seen (as the other families do)."""
    seen_objects: dict = {}
    seen_planes: dict = {}
    for level in sorted(collections, key=level_order):
        collection = collections[level]
        for key in list(collection.objects):
            first = seen_objects.get(key)
            if first is None:
                seen_objects[key] = collection.objects[key]
            else:
                first.merge(collection.objects.pop(key))
        for plane, records in collection.planes.items():
            seen = seen_planes.setdefault(plane, {})
            for key in list(records):
                first = seen.get(key)
                if first is None:
                    seen[key] = records[key]
                else:
                    first.merge(records.pop(key))


def drop_contained(records: dict) -> int:
    """Remove objects that appear unchanged inside a bigger object (a part seen alone and with the rest, e.g. a
    body without its weapon); the bigger one takes the counts. Returns how many were removed."""
    ordered = sorted(records.values(), key=lambda record: record.pens.size)
    removed = 0
    for index, small in enumerate(ordered):
        h, w = small.pens.shape
        opaque = small.pens % 16 != 0
        for big in reversed(ordered[index + 1:]):
            if big.pens.shape[0] < h or big.pens.shape[1] < w or big.pens.size == small.pens.size:
                continue
            found = False
            windows = np.lib.stride_tricks.sliding_window_view(big.pens, (h, w))
            # candidate offsets: the first opaque pixel of the small object must match
            y0, x0 = np.argwhere(opaque)[0]
            candidates = np.argwhere(windows[:, :, y0, x0] == small.pens[y0, x0])
            for y, x in candidates:
                window = windows[y, x]
                if np.array_equal(window[opaque], small.pens[opaque]):
                    found = True
                    break
            if found:
                big.frames += small.frames
                big.first_seen = min(big.first_seen, small.first_seen)
                records.pop(pens_key(small.pens), None)
                removed += 1
                break
    return removed


# ------------------------------------------------------------------------------------------------- sheets
def objects_sheets(collection: LevelCollection, title: str, scale: int, legend_extra: list[str],
                   grouping: str = GROUPING_VRAM_BLOCK, numbers: dict | None = None) -> list:
    """[(file name, Sheet)]: one sheet per size class (sheet_sprites_small/medium/large.png). `numbers`: pattern ->
    object of the sheet index."""
    from .layout import Cell, Panel, Sheet

    records = sorted((record for key, record in collection.objects.items() if key not in collection.discarded),
                     key=lambda record: record.first_seen)
    classes: dict = {name: [] for _, name, _ in SIZE_CLASSES}
    for record in records:
        side = max(record.pens.shape)
        for limit, name, _ in SIZE_CLASSES:
            if limit is None or side <= limit:
                classes[name].append(record)
                break
    result = []
    for limit, name, cols in SIZE_CLASSES:
        group = classes[name]
        if not group:
            continue
        cells = [Cell(record.image(), ref=numbers[record.pattern] if numbers else None) for record in group]
        widest = max(record.pens.shape[1] for record in group)
        cols = max(1, min(cols, MAX_ROW_WIDTH // widest))
        rows = (len(cells) + cols - 1) // cols
        size = f"up to {limit} px" if limit else f"over {SIZE_CLASSES[-2][0]} px"
        panel = Panel(cells, cols, 16, 16, title=f"{title}: {len(group)} {name} objects ({size})",
                      row_labels=[f"{row * cols:04X}" for row in range(rows)], variable_cells=True)
        result.append((f"sheet_sprites_{name}.png", Sheet([panel], legend=[
            f"One cell = one distinct object (touching sprites of one "
            f"{OWNER_LEGEND if grouping == GROUPING_OWNER else 'palette line' if grouping == GROUPING_CONTACT else 'VRAM block and palette line'}), whole, in order of first "
            f"appearance ({len(records)} objects in all sizes).",
            "Colour = most frequent observed palette content.",
            *legend_extra,
        ], scale=scale)))
    return result


def plane_sheets(collection: LevelCollection, title: str, scale: int) -> list:
    """[(file name, Sheet)]: the distinct tiles of plane A, plane B and the window (sheet_plane_a.png, ...)."""
    from .layout import Cell, Panel, Sheet

    result = []
    for plane, label in PLANES:
        records = sorted(collection.planes.get(plane, {}).values(), key=lambda record: record.first_seen)
        if not records:
            continue
        cells = [Cell(record.image()) for record in records]
        rows = (len(cells) + TILE_SHEET_COLUMNS - 1) // TILE_SHEET_COLUMNS
        panel = Panel(cells, TILE_SHEET_COLUMNS, 8, 8, title=f"{title}: {label}, {len(records)} distinct tiles",
                      row_labels=[f"{row * TILE_SHEET_COLUMNS:04X}" for row in range(rows)])
        result.append((f"sheet_{plane}.png", Sheet([panel], legend=[
            f"One cell = one distinct 8x8 tile shown by the {label} (flipped copies merged), in order of first "
            "appearance; pen 0 transparent.",
            "Colour = most frequent observed palette content.",
        ], scale=scale)))
    return result
