import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from pysg import neogeo_fixes as nf
from pysg import neogeo_sheets as sheets
from pysg import sprite_fixes as fixes


def column(x, y, *codes, palette=3, flip=False):
    return x, y, tuple(None if code is None else (code, palette, flip, False) for code in codes)


BODY = (column(0, 0, 1, 2), column(16, 0, 3, 4))
GUN = (column(0, 0, 9, palette=7),)


class NeoGeoFixerTest(unittest.TestCase):
    def pose(self, layout):
        return fixes.normalized(nf.layout_tiles(layout))

    def test_split_gives_each_tile_to_its_character_and_leaves_out_the_removed(self):
        pose = self.pose(BODY)
        fixer = nf.NeoGeoFixer([fixes.split_fix(pose, [{1: 0, 2: 1, 3: 0, 4: fixes.REMOVED}[tile[0]] for tile in pose])])
        first, second = fixer.apply([nf.Placed(BODY, 100, 50)])
        self.assertEqual(first, nf.Placed((column(0, 0, 1), column(16, 0, 3)), 100, 50))
        self.assertEqual(second, nf.Placed((column(0, 0, 2),), 100, 66))
        self.assertEqual(dict(fixer.hits), {0: 1})

    def test_split_of_the_mirrored_pose_with_other_palettes(self):
        pose = self.pose(BODY)
        fixer = nf.NeoGeoFixer([fixes.split_fix(pose, [int(tile[0] > 2) for tile in pose])])
        mirror = (column(0, 0, 3, 4, palette=8, flip=True), column(16, 0, 1, 2, palette=8, flip=True))
        pieces = fixer.apply([nf.Placed(mirror, 10, 0)])
        self.assertEqual(sorted((piece.left, piece.layout[0][2][0][0]) for piece in pieces), [(10, 3), (26, 1)])

    def test_join_keeps_the_drawing_order_and_needs_the_same_place(self):
        body, gun = nf.Placed(BODY, 100, 50), nf.Placed(GUN, 90, 60)
        tiles = [[(code, x + one.left, y + one.top, flips) for code, x, y, flips in nf.layout_tiles(one.layout)]
                 for one in (body, gun)]
        fixer = nf.NeoGeoFixer(fixes.join_fixes(tiles[0], [tiles[1]]))
        joined, = fixer.apply([body, gun])
        self.assertEqual((joined.left, joined.top), (90, 50))
        self.assertEqual(joined.layout, (column(10, 0, 1, 2), column(26, 0, 3, 4), column(0, 10, 9, palette=7)))
        self.assertEqual(nf.layout_tiles(joined.layout)[0][0], 9)           # the gun, drawn last, is on top
        under, = fixer.apply([gun, body])
        self.assertEqual(under.layout[0], column(0, 10, 9, palette=7))
        apart = [body, nf.Placed(GUN, 91, 60)]
        self.assertEqual(fixer.apply(apart), apart)
        shrunk = [nf.Placed(BODY, 100, 50, False), nf.Placed(GUN, 90, 60, False)]
        self.assertEqual(fixer.apply(shrunk), shrunk)

    def test_a_discard_also_takes_the_partial_copies_and_the_same_picture(self):
        partial = (BODY[0],)
        twin = tuple((x, y, tuple((tile[0] + 10, *tile[1:]) for tile in tiles)) for x, y, tiles in BODY)
        pixels = np.ones((20, 16, 16), dtype=np.uint8)
        graphics = SimpleNamespace(sprites=pixels)
        collection = sheets.LevelCollection()
        palette = np.arange(4096, dtype=np.uint16)
        for layout in (BODY, partial, twin, GUN):
            record = collection.objects[layout] = sheets.PatternRecord(layout, (0, len(collection.objects)))
            record.observe(palette)
        fixer = nf.NeoGeoFixer([fixes.discard_fix(self.pose(BODY))])
        self.assertEqual(len(fixer.apply([nf.Placed(BODY, 0, 0)])), 1)      # not yet: it absorbs its copies first
        sheets.drop_contained(collection.objects)
        collection.discarded = fixer.discarded(collection.objects)
        self.assertEqual(collection.discarded, {BODY})
        self.assertEqual(sum(fixer.hits.values()), 1)
        shown = sheets.unique_images(list(collection.objects.values()), graphics, collection.discarded)
        self.assertEqual([record.layout for record, _ in shown], [GUN])


class NeoGeoIndexTest(unittest.TestCase):
    def test_blocks_are_the_parts_of_a_column_with_one_palette(self):
        mixed = ((0, 0, ((1, 3, False, False), (2, 200, False, True), (5, 3, True, False))),)
        self.assertEqual(nf.layout_blocks(mixed), [[3, [1, 0, 0, 0], [5, 0, 32, 1]], [200, [2, 0, 16, 2]]])

    def test_the_digest_of_a_level_changes_with_the_objects_that_corrections_make(self):
        session = SimpleNamespace(path=Path("one"), manifest={"screen": {"width": 320, "height": 224}, "setname": "x"})
        scan = SimpleNamespace(frames=[SimpleNamespace(objects=[nf.Placed(BODY, 0, 0)])])
        palette = np.arange(4096, dtype=np.uint16)

        def digest(*layouts, discarded=()):
            builder = nf.NeoGeoIndexBuilder([session], scan)
            collection = sheets.LevelCollection()
            collection.discarded = set(discarded)
            for layout in layouts:
                builder._number(layout, lambda: nf.layout_blocks(layout))
                record = collection.objects[layout] = sheets.PatternRecord(layout, (0, 0))
                record.observe(palette)
            return builder.level_digest(collection)

        self.assertEqual(digest(BODY), digest(BODY))
        self.assertNotEqual(digest(BODY), digest(BODY, discarded=[BODY]))
        self.assertNotEqual(digest(BODY[:1]), digest(BODY[1:]))     # the same number in the two runs

    def test_index_and_scan_are_read_back(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "manifest.json").write_text("{}", encoding="utf-8")
            session = SimpleNamespace(path=folder, manifest={"setname": "g", "screen": {"width": 320, "height": 224}})
            frame = sheets.ScannedFrame(0, 4, [nf.Placed(BODY, 10, 20), nf.Placed(GUN, 300, -5, False)], [])
            key = nf.scan_key([session], 1)
            nf.save_scan(folder / "work" / nf.SCAN_FILE, key, sheets.Scan([frame], set()))
            self.assertEqual(nf.load_scan(folder / "work" / nf.SCAN_FILE, key).frames, [frame])
            self.assertIsNone(nf.load_scan(folder / "work" / nf.SCAN_FILE, nf.scan_key([session], 2)))
            builder = nf.NeoGeoIndexBuilder([session])
            builder.add_placed(0, 4, frame.objects)
            builder.files["sheet_sprites_small.png"] = {"size": [9, 9], "cells": [[0, 0, 5, 5, builder.numbers[BODY]]]}
            builder.save(folder / fixes.INDEX_FILE, [])
            index = fixes.SheetIndex.load(folder)
            self.assertEqual(index.color_mask, 0xFF)
            self.assertEqual(index.pose(builder.numbers[BODY]), fixes.normalized(nf.layout_tiles(BODY)))
            self.assertEqual([item[1:3] for item in index.frames[0]["objects"]], [[300, -5], [10, 20]])


if __name__ == "__main__":
    unittest.main()
