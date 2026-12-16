import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from pysg import megadrive_fixes as mf
from pysg import megadrive_sheets as sheets
from pysg import sprite_fixes as fixes
from pysg.boards import sega_megadrive as md

BODY, LEGS, GEM = 0x1111, 0x2222, 0x3333


def video_ram(places: dict) -> np.ndarray:
    """`places`: tile number -> word repeated in its 32 bytes (the second half differs: flips matter)."""
    vram = np.zeros(md.VRAM_WORDS, np.uint16)
    for tile, word in places.items():
        vram[tile * 16:tile * 16 + 16] = word
        vram[tile * 16] = 0x1234
    return vram


def sprite(index, x, y, tile, w=1, h=1, palette=1, flip_x=False):
    return md.Sprite(index, x, y, x + 128, w, h, palette << 13 | int(flip_x) << 11 | tile)


class MegaDriveFixesTest(unittest.TestCase):
    def setUp(self):
        self.codes = mf.TileCodes()

    def group(self, vram, *sprites):
        return self.codes.entries(list(sprites), {one.index: one.index for one in sprites}, vram)

    def test_a_pose_does_not_depend_on_the_place_in_the_video_ram(self):
        here = self.group(video_ram({1: BODY, 2: LEGS}), sprite(0, 10, 20, 1, h=2))
        there = self.group(video_ram({700: BODY, 701: LEGS}), sprite(5, 90, 0, 700, h=2, palette=3))
        self.assertEqual(mf.group_pose(here), mf.group_pose(there))
        self.assertNotEqual(mf.group_pattern(here), mf.group_pattern(there))        # another palette line
        self.assertEqual([tile[1:] for tile in sorted(mf.group_pose(here), key=lambda tile: tile[2])],
                         [(0, 0, 0), (0, 8, 0)])

    def test_tiles_are_numbered_down_the_columns_and_empty_ones_left_out(self):
        vram = video_ram({1: BODY, 3: LEGS})                    # 1 2 / 3 4: tiles 2 and 4 empty
        plain, = self.group(vram, sprite(0, 0, 0, 1, w=2, h=2))
        flipped, = self.group(vram, sprite(0, 0, 0, 1, w=2, h=2, flip_x=True))
        self.assertEqual([place[1:] for place in plain[1]], [(0, 0), (0, 8), (8, 0), (8, 8)])
        self.assertEqual([place[1:] for place in flipped[1]], [(8, 0), (8, 8), (0, 0), (0, 8)])
        self.assertEqual(mf.group_pose([flipped]), fixes.mirrored(mf.group_pose([plain])))
        self.assertEqual(len(mf.group_pose([plain])), 2)

    def test_split_gives_whole_sprites_back(self):
        vram = video_ram({1: BODY, 5: GEM})
        group = self.group(vram, sprite(0, 10, 10, 1), sprite(1, 18, 10, 5))
        pose = mf.group_pose(group)
        gem = self.codes.code(vram[5 * 16:6 * 16].tobytes())
        fixer = mf.MegaDriveFixer([fixes.split_fix(pose, [fixes.REMOVED if tile[0] == gem else 0 for tile in pose])])
        kept, = fixer.apply([group])
        self.assertEqual([one.index for one in mf.entry_sprites(kept)], [0])
        mirror = self.group(vram, sprite(0, 18, 10, 1, flip_x=True), sprite(1, 10, 10, 5, flip_x=True))
        kept, = fixer.apply([mirror])
        self.assertEqual([one.x for one in mf.entry_sprites(kept)], [18])
        self.assertEqual(dict(fixer.hits), {0: 2})

    def test_discards_wait_for_the_partial_copies(self):
        group = self.group(video_ram({1: BODY}), sprite(0, 0, 0, 1))
        fixer = mf.MegaDriveFixer([fixes.discard_fix(mf.group_pose(group))])
        self.assertEqual(fixer.apply([group]), [group])
        pens = np.full((8, 8), 17, np.int32)
        records = {"key": sheets.PatternRecord(pens, (0, 0), pose=mf.group_pose(group))}
        self.assertEqual(fixer.discarded(records), {"key"})
        self.assertEqual(dict(fixer.hits), {0: 1})
        records["key"].observe(np.zeros((64, 3), np.uint8), (1,))
        collection = sheets.LevelCollection(objects=records, discarded={"key"})
        self.assertEqual(sheets.objects_sheets(collection, "x", 1, []), [])

    def test_the_index_holds_the_graphics_of_the_tiles(self):
        session = SimpleNamespace(path=Path("one"), manifest={"screen": {"width": 320, "height": 224}, "setname": "x"})
        vram = video_ram({1: BODY, 2: LEGS})
        builder = mf.MegaDriveIndexBuilder([session], self.codes)
        group = self.group(vram, sprite(0, 312, 100, 1, h=2, palette=2))
        builder.add_frame(0, 7, 7, [(mf.group_pattern(group), group, 0)])
        self.assertTrue(builder.seen[0][0][1])                  # 8 pixel tiles: whole on the screen at x 312
        builder.files["sheet.png"] = {"size": [8, 16], "cells": [[0, 0, 8, 16, 0]]}
        with tempfile.TemporaryDirectory() as folder:
            builder.save(Path(folder) / fixes.INDEX_FILE, [])
            index = fixes.SheetIndex.load(Path(folder))
        self.assertEqual((index.family, index.tile), ("megadrive", 8))
        self.assertEqual(index.pose(0), mf.group_pose(group))
        self.assertEqual(index.objects[0][0][0], 2)             # the palette line
        pixels = mf.index_graphics(index.graphics)
        decoded = md.decode_tiles(vram)
        for code, _, y, _ in index.tiles(0):
            np.testing.assert_array_equal(pixels[code], decoded[1 + y // 8])


if __name__ == "__main__":
    unittest.main()
