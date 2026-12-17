"""The corrections of `sprite_fixes` in the animations.

A correction names an object of the sprite sheets. The entities of the animations are wider (everything of one colour
that touches), so the objects of a frame are found and corrected as in the sheets (`AnimationFixer`), then the
entities are rearranged accordingly (`regroup`):

- the characters of a split never end in one entity; what else was in it goes with the one it touches most;
- an object and its missing part are always one entity;
- the pieces taken out of an object disappear;
- a discarded object disappears only when nothing else belongs to its entity: alone it can be litter of the sheets,
  in a character it is a piece of it.

A game without corrections is not touched by any of this."""
from __future__ import annotations

from dataclasses import dataclass, field

from .sprite_fixes import SpriteFixer, group_tiles, normalized

TOUCH_GAP = 2       # pixels between two pieces of one entity


@dataclass(eq=False)
class Unit:
    """An object of the sheets, after the corrections."""
    group: list = field(repr=False)
    split_from: frozenset = frozenset()     # the objects it was split from: never with another piece of the same one
    joined: bool = False
    discarded: bool = False


REMOVED = Unit([])      # of the pieces that a correction takes out


class AnimationFixer:
    def __init__(self, fixes: list[dict], nonempty):
        self.nonempty = nonempty
        self.fixer = SpriteFixer(fixes, nonempty)
        self.discards = self.fixer.take_discards()
        self.sizes = {len(pose) for pose in self.discards}
        self.wanted = {pose for *_, actions in self.fixer.rules for pose in actions} | set(self.discards)

    def _discarded(self, group: list) -> bool:
        tiles = group_tiles(group, self.nonempty)
        return len(tiles) in self.sizes and normalized(tiles) in self.discards

    def apply(self, groups: list) -> list[Unit]:
        """The units of a frame. `groups`: the objects of the sheets, [(entry, tiles), ...] each, where every entry of
        the frame has its own `index`. The entries in no unit were taken out."""
        owner = {entry.index: number for number, group in enumerate(groups) for entry, _ in group}
        corrected = self.fixer.apply(groups)
        sources = [{owner[entry.index] for entry, _ in group} for group in corrected]
        users: dict[int, int] = {}
        for found in sources:
            for number in found:
                users[number] = users.get(number, 0) + 1
        return [Unit(group, frozenset(number for number in found if users[number] > 1), len(found) > 1,
                     self._discarded(group))
                for group, found in zip(corrected, sources)]


def changed(units: list[Unit], total: int) -> bool:
    """Whether the corrections did anything in a frame of `total` entries."""
    return (any(unit.split_from or unit.joined or unit.discarded for unit in units)
            or sum(len(unit.group) for unit in units) != total)


def _contact(a: tuple, b: tuple) -> int:
    """Pixels in common of two boxes (left, top, right, bottom) made larger by TOUCH_GAP."""
    width = min(a[2], b[2]) - max(a[0], b[0]) + TOUCH_GAP
    height = min(a[3], b[3]) - max(a[1], b[1]) + TOUCH_GAP
    return width * height if width > 0 and height > 0 else 0


def regroup(groups: list[list], unit_of: dict[int, Unit], box, colours) -> list[list]:
    """The entities `groups` (lists of nodes in drawing order) with the corrections. `unit_of`: id(node) -> Unit;
    `box(node)`: (left, top, right, bottom); `colours(node)`: set of colour groups."""
    groups = [[node for node in group if unit_of.get(id(node)) is not REMOVED] for group in groups]
    groups = [group for group in groups if group]
    place = {id(node): number for number, node in enumerate(node for group in groups for node in group)}
    # entities with a part of one joined object become one
    first: dict[int, int] = {}
    for number, group in enumerate(groups):
        target = number
        for node in list(group):
            unit = unit_of.get(id(node))
            if unit is None or not unit.joined:
                continue
            other = first.setdefault(id(unit), target)
            if other != target:
                low, high = sorted((other, target))
                groups[low] = groups[low] + groups[high]
                groups[high] = []
                first = {key: low if value == high else value for key, value in first.items()}
                target = low
    result = []
    for group in groups:
        if group:
            result += _separate(sorted(group, key=lambda node: place[id(node)]), unit_of, box, colours)
    return [group for group in result
            if not all((unit := unit_of.get(id(node))) is not None and unit.discarded for node in group)]


def _separate(group: list, unit_of: dict[int, Unit], box, colours) -> list[list]:
    """An entity divided so that no two pieces of one split object stay together."""
    members: dict[int, list] = {}
    for node in group:
        members.setdefault(id(unit_of.get(id(node), node)), []).append(node)
    blocks = list(members.values())
    split_from = [unit.split_from if (unit := unit_of.get(id(block[0]))) is not None else frozenset()
                  for block in blocks]
    origins = [origin for found in split_from for origin in found]
    if len(origins) == len(set(origins)):
        return [group]
    contacts: dict[tuple, int] = {}
    for a in range(len(blocks)):
        for b in range(a + 1, len(blocks)):
            pixels = sum(_contact(box(one), box(other)) for one in blocks[a] for other in blocks[b]
                         if colours(one) & colours(other) or box(one) == box(other))
            if pixels:
                contacts[a, b] = contacts[b, a] = pixels
    # first the pieces of different split objects (the torsos and the legs of two characters), the widest contacts first
    entity = list(range(len(blocks)))           # block -> its entity
    held = [set(found) for found in split_from]
    pieces = [number for number, found in enumerate(split_from) if found]
    for _, a, b in sorted((-contacts[a, b], a, b) for a in pieces for b in pieces if a < b and (a, b) in contacts):
        a, b = entity[a], entity[b]
        if a != b and not held[a] & held[b]:
            held[a] |= held[b]
            entity = [a if found == b else found for found in entity]
    # then the rest, from the pieces outwards: the legs of two characters side by side touch each other more than
    # they touch their torsos
    placed, left = list(pieces), [number for number in range(len(blocks)) if not split_from[number]]
    while left:
        reached = [(number, max(near)[1]) for number in left
                   if (near := [(contacts[number, other], -other) for other in placed if (number, other) in contacts])]
        if not reached:             # only touching each other
            entity = [left[0] if number in left else found for number, found in enumerate(entity)]
            break
        for number, other in reached:
            entity[number] = entity[-other]
            placed.append(number)
            left.remove(number)
    entities: dict[int, set] = {}
    for number, block in enumerate(blocks):
        entities.setdefault(entity[number], set()).update(id(node) for node in block)
    return [[node for node in group if id(node) in chosen] for chosen in entities.values()]
