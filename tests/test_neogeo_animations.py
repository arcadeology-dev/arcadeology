import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest

from pysg.neogeo_animations import split_parts
from pysg.neogeo_sheets import Column


def column(x, y, rows, code):
    tiles = tuple((code + slot, 1, False, False) for slot in range(rows))
    return Column(0, x, y, rows, 15, 255, tiles, y, rows)


class PartTests(unittest.TestCase):
    def test_legs_torso_and_gun_of_metal_slug_2(self):
        # as on screen in Metal Slug 2: codes a few apart, places apart (legs low, torso high, gun beside the torso)
        legs = [column(0, 30, 1, 0x18A86), column(16, 30, 1, 0x18A87)]
        torso = [column(4, 0, 2, 0x18A9D), column(20, 0, 2, 0x18A9F)]
        gun = [column(36, 2, 1, 0x18AA1)]
        parts = split_parts(legs + torso + gun)
        self.assertEqual(sorted(sorted(c.tiles[0][0] for c in part) for part in parts),
                         [[0x18A86, 0x18A87], [0x18A9D, 0x18A9F, 0x18AA1]])

    def test_columns_apart_are_separate_parts(self):
        parts = split_parts([column(0, 0, 2, 0x100), column(40, 0, 2, 0x101)])
        self.assertEqual(len(parts), 2)


if __name__ == "__main__":
    unittest.main()
