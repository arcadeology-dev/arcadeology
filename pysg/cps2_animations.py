"""CPS-2: the objects of every frame of a dense capture (object RAM saved at every frame) as `animations.Item`s.

Same interface as `neogeo_animations.NeoGeoObjects`. A CPS-2 object RAM entry is a block of 16x16 tiles with one
colour group; a character is drawn with several entries (body, wings, shadow...). An entity is the union of the
entries that share a colour group and whose boxes touch, or that have the same box (layers); its parts are its entries, each with its place relative
to the entity's feet. The object RAM of a frame is drawn two frames later (`SPRITE_LAG_FRAMES`, validated at 100%
on 19xx and Giga Wing): the palette of a pose is the one of the frame it is shown on.
"""
from __future__ import annotations

import numpy as np

from . import render
from .animation_fixes import REMOVED, AnimationFixer, changed, regroup
from .animations import Item
from .boards import capcom_cps2 as cps2
from .progress import ProgressReporter
from .sprite_fixes import game_fixes

TOUCH_GAP = 2              # pixels between two entries of one entity
LEARN_EVERY = 5            # frames between two read to learn the grouping of the sheets (only with corrections)
GRID = 64                  # pixels: cells of the grid that limits the touch tests
WRAP = 0x400               # sprite coordinates are 10 bits
SHOT_LAG = cps2.SPRITE_LAG_FRAMES

SESSION_SHARES = (*cps2.OBJECT_RAM_SHARES, ":output")


def is_cps2_session(session) -> bool:
    return all(session.has_share(tag) for tag in cps2.OBJECT_RAM_SHARES)


def missing_data(session) -> list[str]:
    """What a CPS-2 session lacks for animations (empty = nothing)."""
    missing = [tag for tag in SESSION_SHARES if not session.has_share(tag)]
    try:
        session.watch(*cps2.OBJECT_RAM_BANK_WATCH)
    except KeyError:
        missing.append("object RAM bank")
    return missing


def dense(session) -> bool:
    """The object RAM saved at every frame (a stretch captured with -ShareEvery 1)."""
    shares = {share["tag"]: share for share in session.manifest.get("frame_shares", [])}
    return all(shares.get(tag, {}).get("every", 1) == 1 for tag in cps2.OBJECT_RAM_SHARES)


class Cps2Objects:
    """Objects of a dense CPS-2 session, frame by frame; `layouts[pattern]` renders a pattern."""

    shot_lag = SHOT_LAG     # a screenshot of frame index i shows the objects of index i - shot_lag
    corrections = None      # animation_fixes.AnimationFixer: the corrections made by the user
    board = None            # cps2_grouping.Cps2Board: the objects of the sheets, only with corrections

    def __init__(self, session):
        self.session = session
        self.tiles = cps2.decode(session.region(cps2.GFX_REGION), cps2.SPRITE_LAYOUT)
        self._empty: dict[int, bool] = {}
        self._shapes: dict[tuple, tuple] = {}     # (tile codes, width) -> non-empty (code, dx, dy)
        self.object_rams = [session.share_frames(tag) for tag in cps2.OBJECT_RAM_SHARES]
        self.output = session.share_frames(":output")
        self.bank = session.watch(*cps2.OBJECT_RAM_BANK_WATCH)
        screen = session.manifest["screen"]
        self.width, self.height = int(screen["width"]), int(screen["height"])
        self.layouts: list[tuple] = []
        self._ids: dict[tuple, int] = {}
        fixes = game_fixes(str(session.manifest.get("setname")), session.manifest.get("parent"))
        if fixes:
            self.corrections = AnimationFixer(fixes, lambda code: not self.empty(code))

    def _bank_ram(self, index: int):
        if index >= len(self.bank):
            return None
        from .session import share_has_frame

        ram = self.object_rams[cps2.decode_object_ram_bank(self.bank[index])]
        return ram if index < len(ram) and share_has_frame(ram, index) else None

    def indexes(self) -> list[int]:
        count = min(self.session.nframes, len(self.bank), len(self.output))
        return [index for index in range(count) if self._bank_ram(index) is not None]

    def pattern(self, layout: tuple) -> int:
        pattern = self._ids.get(layout)
        if pattern is None:
            pattern = self._ids[layout] = len(self.layouts)
            self.layouts.append(layout)
        return pattern

    def empty(self, code: int) -> bool:
        code %= len(self.tiles)
        value = self._empty.get(code)
        if value is None:
            value = self._empty[code] = bool((self.tiles[code] == cps2.TRANSPARENT).all())
        return value

    def entries(self, index: int) -> list[tuple[int, bool, bool, tuple]]:
        """The visible entries of frame `index`, in object RAM order (later ones on top): (colour group, flip x,
        flip y, ((code, x, y), ...)) with signed screen coordinates; empty and off-screen tiles left out."""
        return [entry for _, entry in self._numbered_entries(index)]

    def _frame_data(self, index: int) -> tuple:
        """(object RAM, output registers) of a frame. MAME reads the output registers (sprite offsets) when the frame
        is drawn: one frame after the object RAM."""
        return (np.asarray(self._bank_ram(index)[index]),
                np.asarray(self.output[min(index + 1, len(self.output) - 1)]))

    def _numbered_entries(self, index: int) -> list[tuple[int, tuple]]:
        """The entries with their places in the object RAM."""
        if self._bank_ram(index) is None:
            return []
        result = []
        for number, sprite in enumerate(cps2.iter_sprite_objects(*self._frame_data(index))):
            # the non-empty tiles of a block and their places in it repeat from frame to frame: computed once
            key = (sprite.tile_codes, sprite.width)
            shape = self._shapes.get(key)
            if shape is None:
                shape = self._shapes[key] = tuple(
                    (code % len(self.tiles), (n % sprite.width) * 16, (n // sprite.width) * 16)
                    for n, code in enumerate(sprite.tile_codes) if not self.empty(code))
            tiles = []
            for code, dx, dy in shape:
                # cps2.sprite_tile_positions: every tile wrapped to 10 bits on its own, then signed
                x = ((sprite.x + dx) & 0x3ff) - cps2.SCREEN_ORIGIN_X
                y = ((sprite.y + dy) & 0x3ff) - cps2.SCREEN_ORIGIN_Y
                x = x - WRAP if x >= WRAP // 2 else x
                y = y - WRAP if y >= WRAP // 2 else y
                if -16 < x < self.width and -16 < y < self.height:
                    tiles.append((code, x, y))
            if tiles:
                result.append((number, (sprite.color_group, sprite.flip_x, sprite.flip_y, tuple(tiles))))
        return result

    def _sheet_board(self):
        """The grouping of the sprite sheets, chosen and learned on this session."""
        from . import cps2_grouping
        from .boards import capcom_cps1 as cps1

        setname, parent = str(self.session.manifest.get("setname")), self.session.manifest.get("parent")
        board = cps2_grouping.Cps2Board(self.tiles, np.any(self.tiles != cps2.TRANSPARENT, axis=(1, 2)),
                                        cps2_grouping.profile_grouping(setname, parent),
                                        cps1.profile_linked_colors(setname, parent))
        indexes = self.indexes()
        if board.grouping == cps2_grouping.GROUPING_AUTO:
            step = max(1, len(indexes) // cps2_grouping.AUTO_FRAMES)
            board.choose_grouping(self._frame_data(index) for index in indexes[::step])
        if board.grouping == cps2_grouping.GROUPING_CONTACT:
            board.learn_poses((self._frame_data(index) for index in indexes[::LEARN_EVERY]), self.width, self.height)
        return board

    def collect(self, first: int = 0, last: int | None = None, label: str = "") -> list[tuple[int, list[Item]]]:
        return list(self.iter_frames(first, last, label))

    def iter_frames(self, first: int = 0, last: int | None = None, label: str = ""):
        """(frame index, items) one frame at a time (nothing kept: see `animations.collect`)."""
        indexes = [index for index in self.indexes() if index >= first and (last is None or index <= last)]
        progress = ProgressReporter(len(indexes), label)
        for index in indexes:
            progress.advance()
            yield index, [self._item(group) for group in self.frame_groups(index)]

    def frame_groups(self, index: int) -> list[list]:
        """The entities of frame `index`: lists of entries (see `entries`)."""
        if self.corrections is None:
            return entities(self.entries(index))
        numbered = self._numbered_entries(index)
        groups = entities([entry for _, entry in numbered])
        if not numbered:
            return groups
        if self.board is None:
            self.board = self._sheet_board()
        data = self._frame_data(index)
        objects = [group for _, group in self.board.sprite_objects(*data)]
        units = self.corrections.apply(objects)
        total = sum(len(group) for group in objects)
        if not changed(units, total):
            return groups
        # the board numbers the blocks with something drawn from the last one
        places = [number for number, sprite in enumerate(cps2.iter_sprite_objects(*data))
                  if not all(self.empty(code) for code in sprite.tile_codes)][::-1]
        owner = {places[block.index]: unit for unit in units for block, _ in unit.group}
        unit_of = {id(entry): owner.get(number, REMOVED) for number, entry in numbered}
        return corrected_entities(groups, unit_of)

    @staticmethod
    def _layout(entry: tuple, x0: int, y0: int) -> tuple:
        color, flip_x, flip_y, tiles = entry
        return color, flip_x, flip_y, tuple((code, x - x0, y - y0) for code, x, y in tiles)

    def _item(self, group: list) -> Item:
        """The entity's pattern is the list of its entries (each a part pattern, kept once) with their places, in
        drawing order, packed in bytes: a boss changes its picture at every frame, its entries much less."""
        x0, y0, x1, y1 = box(group)
        boxes = [box([entry]) for entry in group]
        ids = {}
        for number in sorted(range(len(group)), key=lambda n: boxes[n][0]):   # parts left to right
            left, top, _, _ = boxes[number]
            ids[number] = self.pattern(self._layout(group[number], left, top))
        parts = [(ids[n], (boxes[n][0] + boxes[n][2] - x0 - x1) // 2, boxes[n][3] - y1)
                 for n in sorted(range(len(group)), key=lambda n: boxes[n][0])]
        if len(group) == 1:                 # one entry: the entity is its part
            pattern = ids[0]
        else:
            pattern = self.pattern(np.array([(ids[n], boxes[n][0] - x0, boxes[n][1] - y0) for n in range(len(group))],
                                            np.int32).tobytes())
        return Item(pattern, x0, y0, x1 - x0, y1 - y0, frozenset(entry[0] for entry in group), tuple(parts))

    def palette(self, index: int) -> np.ndarray:
        frames = self.session.frames
        frame = frames[min(index + self.shot_lag, len(frames) - 1)]
        return self.session.palettes[int(frame["pal"])]

    def render(self, pattern: int, index: int) -> np.ndarray:
        """(h, w) ARGB of a pattern with the palette of the frame it is shown on."""
        layout = self.layouts[pattern]
        entries = [(self.layouts[part], x, y) for part, x, y in np.frombuffer(layout, np.int32).reshape(-1, 3)]             if isinstance(layout, bytes) else [(layout, 0, 0)]
        palette = self.palette(index)
        width = max(int(dx) + x + 16 for entry, dx, _ in entries for _, x, _ in entry[3])
        height = max(int(dy) + y + 16 for entry, _, dy in entries for _, _, y in entry[3])
        image = np.zeros((height, width), np.uint32)
        for (color, flip_x, flip_y, tiles), dx, dy in entries:
            pens = palette[color * cps2.COLOR_GRANULARITY:(color + 1) * cps2.COLOR_GRANULARITY]
            for code, x, y in tiles:
                render.blit(image, self.tiles[code], int(dx) + x, int(dy) + y, pens, cps2.TRANSPARENT, flip_x, flip_y)
        return image


def box(group: list) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of entries."""
    xs = [x for entry in group for _, x, _ in entry[3]]
    ys = [y for entry in group for _, _, y in entry[3]]
    return min(xs), min(ys), max(xs) + 16, max(ys) + 16


def corrected_entities(groups: list[list], unit_of: dict) -> list[list]:
    """`animation_fixes.regroup` on entries."""
    return regroup(groups, unit_of, lambda entry: box([entry]), lambda entry: {entry[0]})


def _touch(a: tuple, b: tuple) -> bool:
    return (a[0] - TOUCH_GAP <= b[2] and b[0] - TOUCH_GAP <= a[2]
            and a[1] - TOUCH_GAP <= b[3] and b[1] - TOUCH_GAP <= a[3])


def entities(entries: list) -> list[list]:
    """Entries with the same colour group whose boxes touch, or with the same box, joined (union-find), in object
    RAM order. Only entries of one colour group, or with one box, are compared (the groups do not depend on the
    order of the joins)."""
    parent = list(range(len(entries)))
    boxes = [box([entry]) for entry in entries]

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j):
        root_i, root_j = find(i), find(j)
        if root_i != root_j:
            parent[root_i] = root_j

    by_color: dict[int, list[int]] = {}
    by_box: dict[tuple, int] = {}
    for i, entry in enumerate(entries):
        by_color.setdefault(entry[0], []).append(i)
        if boxes[i] in by_box:                  # one sprite drawn in layers of two colour groups (Giga Wing's planes)
            join(by_box[boxes[i]], i)
        else:
            by_box[boxes[i]] = i
    for members in by_color.values():
        # a grid: two boxes touch only if their spans widened by TOUCH_GAP share a cell (many bullets of one colour)
        cells: dict[tuple, list[int]] = {}
        for i in members:
            x0, y0, x1, y1 = boxes[i]
            for cx in range((x0 - TOUCH_GAP) // GRID, x1 // GRID + 1):
                for cy in range((y0 - TOUCH_GAP) // GRID, y1 // GRID + 1):
                    cells.setdefault((cx, cy), []).append(i)
        for cell in cells.values():
            for n, i in enumerate(cell):
                a = boxes[i]
                for j in cell[n + 1:]:
                    root_i, root_j = find(i), find(j)
                    if root_i != root_j and _touch(a, boxes[j]):    # already joined: nothing to test
                        parent[root_i] = root_j
    groups: dict[int, list] = {}
    for i, entry in enumerate(entries):
        groups.setdefault(find(i), []).append(entry)
    return list(groups.values())
