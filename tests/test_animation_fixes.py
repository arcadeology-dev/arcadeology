import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

from pysg import neogeo_animations as na
from pysg import sprite_fixes as sf
from pysg.animation_fixes import REMOVED, AnimationFixer, Unit, changed, regroup
from pysg.neogeo_sheets import Column


class Entry(NamedTuple):
    index: int
    attr: int = 0


class Node:
    def __init__(self, name, x, y, w=16, h=16, color=1):
        self.name, self.box, self.colours = name, (x, y, x + w, y + h), {color}


def names(groups):
    return sorted("".join(sorted(node.name for node in group)) for group in groups)


def arrange(groups, units):
    return names(regroup(groups, {id(node): unit for node, unit in units.items()},
                         lambda node: node.box, lambda node: node.colours))


class RegroupTests(unittest.TestCase):
    def test_split_characters_take_the_parts_they_touch_most(self):
        # two soldiers in one entity: torsos A, B split by a correction; legs a, b are other objects of the sheets
        a1, b1 = Node("A", 0, 0), Node("B", 14, 0)
        a2, b2 = Node("a", 1, 16), Node("b", 15, 16)
        split = frozenset({7})
        self.assertEqual(arrange([[a1, b1, a2, b2]], {a1: Unit([], split), b1: Unit([], split),
                                                      a2: Unit([]), b2: Unit([])}), ["Aa", "Bb"])

    def test_joined_object_brings_its_entities_together(self):
        body, sword, shadow = Node("B", 0, 0), Node("S", 40, 0, color=2), Node("w", 100, 0)
        joined = Unit([], joined=True)
        self.assertEqual(arrange([[body], [sword], [shadow]], {body: joined, sword: joined, shadow: Unit([])}),
                         ["BS", "w"])

    def test_discard_spares_the_pieces_of_a_character(self):
        wing, boss, litter = Node("w", 0, 0), Node("B", 16, 0), Node("l", 90, 0)
        self.assertEqual(arrange([[wing, boss], [litter]], {wing: Unit([], discarded=True), boss: Unit([]),
                                                            litter: Unit([], discarded=True)}), ["Bw"])

    def test_removed_pieces_disappear(self):
        body, knife = Node("B", 0, 0), Node("k", 16, 0)
        self.assertEqual(arrange([[body, knife]], {body: Unit([]), knife: REMOVED}), ["B"])


class FixerTests(unittest.TestCase):
    def groups(self):
        return [[(Entry(0), [(10, 0, 0)]), (Entry(1), [(11, 16, 0)])], [(Entry(2), [(12, 50, 0)])]]

    def test_units_of_a_split_and_of_a_join(self):
        pose = sf.normalized([(10, 0, 0, 0), (11, 16, 0, 0)])
        units = AnimationFixer([sf.split_fix(pose, [0, 1])], bool).apply(self.groups())
        self.assertEqual([unit.split_from for unit in units], [{0}, {0}, set()])
        self.assertTrue(changed(units, 3))
        fixes = sf.join_fixes([(10, 0, 0, 0), (11, 16, 0, 0)], [[(12, 50, 0, 0)]])
        units = AnimationFixer(fixes, bool).apply(self.groups())
        self.assertEqual([(len(unit.group), unit.joined) for unit in units], [(3, True)])

    def test_nothing_changes_without_a_matching_pose(self):
        fixer = AnimationFixer([sf.discard_fix(((99, 0, 0, 0),))], bool)
        self.assertFalse(changed(fixer.apply(self.groups()), 3))


class NeoGeoCorrectionTests(unittest.TestCase):
    def column(self, number, x, codes):
        tiles = tuple((code, 1, False, False) for code in codes)
        return Column(number, x, 0, len(tiles), 15, 255, tiles, 0, len(tiles))

    def entities(self, fixes):
        graphics = SimpleNamespace(sprites=np.ones((64, 16, 16), np.uint8))
        columns = [self.column(1, 0, (10, 11, 12)), self.column(2, 16, (20, 21, 22))]
        groups = na._Corrections(fixes, graphics).entities(columns, columns)
        return sorted(sorted((c.x, c.y + 16 * slot, tile[0]) for c in group for slot, tile in enumerate(c.tiles) if tile)
                      for group in groups)

    def test_a_column_is_cut_between_two_characters(self):
        pose = sf.normalized([(code, x, 16 * row, 0) for x, codes in ((0, (10, 11, 12)), (16, (20, 21, 22)))
                              for row, code in enumerate(codes)])
        pieces = [0 if tile[2] == 0 else 1 for tile in pose]
        self.assertEqual(self.entities([sf.split_fix(pose, pieces)]),
                         [[(0, 0, 10), (16, 0, 20)], [(0, 16, 11), (0, 32, 12), (16, 16, 21), (16, 32, 22)]])
        pieces = [sf.REMOVED if tile[2] == 32 else 0 for tile in pose]
        self.assertEqual(self.entities([sf.split_fix(pose, pieces)]),
                         [[(0, 0, 10), (0, 16, 11), (16, 0, 20), (16, 16, 21)]])


if __name__ == "__main__":
    unittest.main()
