"""CPS-2: the blocks of the object RAM joined into whole characters for the sprite sheets.

The hardware list says nothing about characters: each entry is a block of 16x16 tiles. graphics_options.object_grouping
of the game's profile:

- "blocks": one sprite per entry (shoot'em ups: coins, bullets and the parts of a boss move on their own, joined they
  would make a new picture at every frame);
- "auto" (default): "contact" if it gives fewer different pictures than "blocks" on a sample of the frames;
- "contact": blocks of one colour group, near in the list, whose boxes touch, are one object (the rule of the
  CPS-1, `capcom_cps1.group_entries`, with the same splitting of overlapping characters), then the equipment drawn
  with other colours (the shields and swords of Dungeons & Dragons) joins the body it covers.

Equipment is learned from the captures (`Equipment`): a colour group mostly seen over a larger object that is next to
it in the list. Pictures that go with many different bodies (dust, sparks) and shadows (one colour) stay apart.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from .boards import capcom_cps1 as cps1
from .boards import capcom_cps2 as cps2

GROUPING_BLOCKS = "blocks"
GROUPING_CONTACT = cps1.GROUPING_CONTACT
GROUPING_AUTO = "auto"
GROUPINGS = (GROUPING_AUTO, GROUPING_BLOCKS, GROUPING_CONTACT)
AUTO_FRAMES = 1500          # frames read to choose the grouping
WRAP = 0x400                # sprite coordinates are 10 bits
MAX_GAP = 5                 # entries of other colours (a weapon) between two blocks of one object: fewer than this
SMALLER = 2                 # equipment is at most 1/SMALLER of its body
EQUIPMENT_SHARE = 0.35      # a colour group is equipment when this share of its objects lies over a body...
EQUIPMENT_SEEN = 8          # ...and this many objects of it did
SHARED_BODIES = 3           # a tile seen over bodies of this many colour groups is an effect (dust), not equipment


@dataclass(frozen=True)
class Block:
    """An object RAM entry in the terms of the CPS-1 grouping: place from the topmost entry, attribute bits 0-4
    colour group, 5-6 flips, 8-15 size."""

    index: int
    x: int
    y: int
    code: int
    attr: int
    sprite: cps2.Cps2Sprite


def _signed(value: int) -> int:
    value &= WRAP - 1
    return value - WRAP if value >= WRAP // 2 else value


def _cells(group) -> list[tuple[int, int]]:
    return [(x, y) for _, tiles in group for _, x, y in tiles]


def _covers(a, b) -> int:
    """How many tiles of `a` lie over tiles of `b`."""
    ax0, ay0, ax1, ay1 = cps1._tiles_box([tile for _, tiles in a for tile in tiles])
    near = [(x, y) for x, y in _cells(b) if ax0 - 16 < x < ax1 and ay0 - 16 < y < ay1]
    return sum(any(abs(x - u) < 16 and abs(y - v) < 16 for u, v in near) for x, y in _cells(a)) if near else 0


class Equipment:
    """Joins to each body the smaller objects of other colours drawn over it and next to it in the list."""

    def __init__(self, shadow):
        self.shadow = shadow                # tile -> drawn with one colour
        self.seen: Counter = Counter()      # colour group -> objects
        self.over: Counter = Counter()      # colour group -> objects over a larger one
        self.bodies: dict[tuple, set] = {}  # (colour group, tile) -> colour groups of the larger objects

    def _flat(self, group) -> bool:
        return all(self.shadow(tile) for _, tiles in group for tile, _, _ in tiles)

    def _bodies(self, number: int, groups, sizes, flat, places) -> list[tuple[int, int, int]]:
        """(tiles covered, size, number) of the larger objects that object `number` lies over, next in the list."""
        group = groups[number]
        color = group[0][0].attr & 0x1F
        near = {places[place] for sprite, _ in group for place in (sprite.index - 1, sprite.index + 1)
                if place in places}
        found = []
        for other in near - {number}:
            if (groups[other] is None or flat[other] or sizes[number] * SMALLER > sizes[other]
                    or groups[other][0][0].attr & 0x1F == color):
                continue
            covered = _covers(group, groups[other])
            if covered:
                found.append((covered, sizes[other], other))
        return found

    @staticmethod
    def _places(groups) -> dict[int, int]:
        return {sprite.index: number for number, group in enumerate(groups) for sprite, _ in group}

    def learn(self, groups) -> None:
        """The objects of one frame, each of one colour group."""
        places, sizes = self._places(groups), [len(_cells(group)) for group in groups]
        flat = [self._flat(group) for group in groups]
        for number, group in enumerate(groups):
            if flat[number]:
                continue
            color = group[0][0].attr & 0x1F
            self.seen[color] += 1
            bodies = self._bodies(number, groups, sizes, flat, places)
            if bodies:
                self.over[color] += 1
                colors = {groups[other][0][0].attr & 0x1F for _, _, other in bodies}
                for _, tiles in group:
                    for tile, _, _ in tiles:
                        self.bodies.setdefault((color, tile), set()).update(colors)

    def is_equipment(self, group) -> bool:
        color = group[0][0].attr & 0x1F
        if self.over[color] < EQUIPMENT_SEEN or self.over[color] < EQUIPMENT_SHARE * self.seen[color]:
            return False
        return all(len(self.bodies.get((color, tile), ())) < SHARED_BODIES for _, tiles in group for tile, _, _ in tiles)

    def join(self, groups) -> list:
        """The objects of one frame with their equipment, in list order."""
        groups = list(groups)
        places, sizes = self._places(groups), [len(_cells(group)) for group in groups]
        flat = [self._flat(group) for group in groups]
        loose = [number for number, group in enumerate(groups) if not flat[number] and self.is_equipment(group)]
        joined = True
        while loose and joined:         # a piece may be next to another piece of the same body
            joined = False
            for number in sorted(loose, key=lambda number: sizes[number]):
                bodies = self._bodies(number, groups, sizes, flat, places)
                if not bodies:
                    continue
                body = max(bodies)[2]
                groups[body] = sorted(groups[body] + groups[number], key=lambda entry: entry[0].index)
                for sprite, _ in groups[number]:
                    places[sprite.index] = body
                groups[number] = None
                loose.remove(number)
                if body in loose:
                    loose.remove(body)
                joined = True
                break
        return [group for group in groups if group is not None]


class Cps2Board:
    """The module `capcom_cps2` as a board of the sheet pipeline, with the grouping of one game."""

    family = "cps2"

    def __init__(self, decoded, nonempty, grouping: str = GROUPING_CONTACT, linked: dict[int, int] | None = None):
        self.grouping = grouping
        self.linked = linked or {}
        self.count = len(nonempty)
        self.nonempty = nonempty
        empty = np.flatnonzero(~nonempty)
        self.empty_code = int(empty[0]) if empty.size else None
        colors = np.zeros(self.count, np.int32)
        for pen in range(16):
            if pen != cps2.TRANSPARENT:
                colors += np.any(decoded == pen, axis=(1, 2))
        self.one_color = colors <= 1
        self.poses: cps1.PoseSplitter | None = None
        self.equipment: Equipment | None = None
        self.fixer = None                   # sprite_fixes.SpriteFixer: the corrections made by the user

    def __getattr__(self, name):
        return getattr(cps2, name)

    def entries(self, object_ram, output_registers) -> list[tuple[Block, list[tuple[int, int, int]]]]:
        """The blocks with something drawn, topmost first (the hardware draws later entries over earlier ones), and
        their non-empty tiles (ROM tile, x, y) with signed screen coordinates."""
        result = []
        for sprite in reversed(cps2.iter_sprite_objects(object_ram, output_registers)):
            x0, y0 = _signed(sprite.x - cps2.SCREEN_ORIGIN_X), _signed(sprite.y - cps2.SCREEN_ORIGIN_Y)
            tiles = [(code % self.count, x0 + n % sprite.width * 16, y0 + n // sprite.width * 16)
                     for n, code in enumerate(sprite.tile_codes) if self.nonempty[code % self.count]]
            if tiles:
                attr = (sprite.color_group | sprite.flip_x << 5 | sprite.flip_y << 6
                        | (sprite.width - 1) << 8 | (sprite.height - 1) << 12)
                result.append((Block(len(result), x0, y0, sprite.tile_codes[0] % self.count, attr, sprite), tiles))
        return result

    def choose_grouping(self, frames) -> str:
        """The grouping that gives fewer different pictures on `frames` ((object RAM, output registers) each)."""
        blocks, objects = set(), set()
        for frame in frames:
            for group in self._contact(self.entries(*frame)):
                x0, y0 = min(sprite.x for sprite, _ in group), min(sprite.y for sprite, _ in group)
                # the size bits count, the colour group does not: the sheets show it as a variant
                picture = [(sprite.code, sprite.attr & 0xFF60, sprite.x - x0, sprite.y - y0) for sprite, _ in group]
                objects.add(tuple(picture))
                blocks.update(part[:2] for part in picture)
        self.grouping = GROUPING_CONTACT if len(objects) < len(blocks) else GROUPING_BLOCKS
        return self.grouping

    def learn_poses(self, frames, width: int, height: int) -> None:
        """First pass over the object RAM to be read, (object RAM, output registers) per frame: the poses seen alone
        and the colours of the equipment."""
        poses = cps1.PoseSplitter(lambda tile: True, width, height)
        equipment = Equipment(lambda tile: bool(self.one_color[tile]))
        for frame in frames:
            groups = self._contact(self.entries(*frame))
            poses.learn(groups)
            equipment.learn(groups)
        self.poses, self.equipment = poses, equipment

    def _contact(self, entries) -> list:
        return cps1.group_entries(entries, cps1.GROUPING_CONTACT, self.linked, MAX_GAP)

    def sprite_objects(self, object_ram, output_registers) -> list[tuple[cps2.Cps2Sprite, list]]:
        """The objects of a frame and the blocks of each."""
        entries = self.entries(object_ram, output_registers)
        if self.grouping == GROUPING_BLOCKS:
            groups = [[entry] for entry in entries]
        else:
            groups = self._contact(entries)
            if self.poses is not None:
                groups = self.equipment.join(self.poses.split(groups))
        if self.fixer is not None:
            groups = self.fixer.apply(groups)
        return [(group[0][0].sprite if len(group) == 1 else cps1.object_descriptor(group, self.empty_code, WRAP - 1),
                 group) for group in groups]


def profile_grouping(setname: str, parent: str | None = None) -> str:
    """graphics_options.object_grouping of the game's profile or "auto"."""
    return cps1.profile_grouping(setname, parent, GROUPINGS, GROUPING_AUTO)
