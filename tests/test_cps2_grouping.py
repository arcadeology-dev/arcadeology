import unittest

import environment  # noqa: F401  (Italian, shareable profiles)

import numpy as np

from pysg import cps2_grouping as grouping
from pysg.boards import capcom_cps2 as cps2

EMPTY, BODY, SHIELD, SHADOW, DUST = 0, 16, 64, 80, 96
REGISTERS = np.array([0, 0, 0, 0, 0, 0, 0, 0, 0, 0x40, 0, 0x10], np.uint8)


def decoded():
    tiles = np.full((256, 16, 16), cps2.TRANSPARENT, np.uint8)
    for code in range(16, 256):
        tiles[code] = 1
        if not SHADOW <= code < SHADOW + 16:
            tiles[code, :8] = 2
    return tiles


def ram(*blocks):
    """Blocks (x, y, code, colour group, width, height), the first one drawn under the others."""
    words = np.zeros(cps2.OBJECT_RAM_SIZE // 2, ">u2")
    for number, (x, y, code, color, width, height) in enumerate(blocks):
        words[number * 4:number * 4 + 4] = (x + 0x40, y + 0x10, code, color | (width - 1) << 8 | (height - 1) << 12)
    words[len(blocks) * 4 + 1] = 0x8000
    return np.frombuffer(words.tobytes(), np.uint8)


def board(mode=grouping.GROUPING_CONTACT):
    tiles = decoded()
    return grouping.Cps2Board(tiles, np.any(tiles != cps2.TRANSPARENT, axis=(1, 2)), mode)


def knight(x, y, color=1):
    """Shadow, legs, torso (off the grid of the legs) and shield."""
    return [(x, y + 64, SHADOW, 13, 2, 1), (x, y + 32, BODY, color, 2, 2), (x + 8, y, BODY + 2, color, 2, 2),
            (x + 24, y + 16, SHIELD, 9, 1, 2)]


def learned(*extra):
    result = board()
    frames = [(ram(*knight(40 + n * 4, 60)), REGISTERS) for n in range(12)] + list(extra)
    result.learn_poses(frames, 384, 224)
    return result


class Cps2GroupingTests(unittest.TestCase):
    def test_character_is_joined_with_its_shield_and_without_its_shadow(self):
        objects = learned().sprite_objects(ram(*knight(100, 60)), REGISTERS)
        self.assertEqual(sorted(len(group) for _, group in objects), [1, 3])
        character = max(objects, key=lambda item: len(item[1]))[0]
        self.assertEqual({part[2] for part in character.parts}, {0, (1 - 9) & 0x1F})
        self.assertEqual((character.x - cps2.SCREEN_ORIGIN_X, character.y - cps2.SCREEN_ORIGIN_Y), (100, 60))

    def test_effect_seen_over_many_bodies_stays_apart(self):
        dusty = [(ram((50, 60, BODY, color, 2, 4), (50, 110, DUST, 7, 2, 1)), REGISTERS) for color in (1, 2, 3)] * 4
        result = learned(*dusty)
        objects = result.sprite_objects(ram((50, 60, BODY, 1, 2, 4), (50, 110, DUST, 7, 2, 1)), REGISTERS)
        self.assertEqual([len(group) for _, group in objects], [1, 1])

    def test_pieces_joined_by_a_later_block_however_many_they_are(self):
        # three separate pieces of one body, then the block that touches them all (last in the list: first here)
        blocks = [(100, 60, BODY, 1, 1, 4), (116, 60, BODY + 1, 1, 1, 1), (116, 108, BODY + 2, 1, 1, 1),
                  (84, 60, BODY + 3, 1, 1, 4)]
        result = board()
        groups = result._contact(result.entries(ram(*blocks), REGISTERS))
        self.assertEqual([len(group) for group in groups], [4])

    def test_one_block_keeps_its_descriptor(self):
        frame = ram((100, 60, BODY, 1, 2, 2))
        expected = cps2.iter_sprite_objects(frame, REGISTERS)
        for mode in (grouping.GROUPING_BLOCKS, grouping.GROUPING_CONTACT):
            self.assertEqual([sprite for sprite, _ in board(mode).sprite_objects(frame, REGISTERS)], expected)

    def test_block_beyond_the_left_edge_has_signed_coordinates(self):
        (entry, tiles), = board().entries(ram((-20, 60, BODY, 1, 2, 1)), REGISTERS)
        self.assertEqual([(x, y) for _, x, y in tiles], [(-20, 60), (-4, 60)])

    def test_corrections_are_applied_after_the_grouping(self):
        from pysg import sprite_fixes

        frame = ram(*knight(100, 60))
        result = learned()
        drawn = lambda tile: bool(result.nonempty[tile])        # noqa: E731
        group = max((group for _, group in result.sprite_objects(frame, REGISTERS)), key=len)
        tiles = sprite_fixes.group_tiles(group, drawn)
        pose = sprite_fixes.normalized(tiles)
        shield = [sprite_fixes.REMOVED if SHIELD <= tile[0] < SHIELD + 32 else 0 for tile in pose]
        result.fixer = sprite_fixes.SpriteFixer([sprite_fixes.split_fix(pose, shield)], drawn)
        self.assertEqual(sorted(len(group) for _, group in result.sprite_objects(frame, REGISTERS)), [1, 2])
        shadow = min((group for _, group in result.sprite_objects(frame, REGISTERS)), key=len)
        result.fixer = sprite_fixes.SpriteFixer(
            [sprite_fixes.discard_fix(pose),
             sprite_fixes.discard_fix(sprite_fixes.normalized(sprite_fixes.group_tiles(shadow, drawn)))], drawn)
        self.assertEqual(result.sprite_objects(frame, REGISTERS), [])

    def test_automatic_choice(self):
        walking = [(ram(*knight(40 + n, 60)[1:3]), REGISTERS) for n in range(8)]
        self.assertEqual(board(grouping.GROUPING_AUTO).choose_grouping(walking), grouping.GROUPING_CONTACT)
        coins = [(ram((40, 60, BODY, 1, 1, 1), (40 + n, 60 + n % 5, BODY, 1, 1, 1)), REGISTERS) for n in range(12)]
        self.assertEqual(board(grouping.GROUPING_AUTO).choose_grouping(coins), grouping.GROUPING_BLOCKS)


if __name__ == "__main__":
    unittest.main()
