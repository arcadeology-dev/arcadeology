import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from pysg import cps2_tilemaps
from pysg.boards import capcom_cps2
from pysg.boards.capcom_cps2 import Cps2TileGraphics
from pysg.layout import HIGHLIGHT


def _graphics(scroll2=None, scroll3=None):
    return Cps2TileGraphics(
        scroll1=np.full((1, 8, 8), 15, dtype=np.uint8),
        scroll1_right=np.full((1, 8, 8), 15, dtype=np.uint8),
        scroll2=scroll2 if scroll2 is not None else np.full((1, 16, 16), 15, dtype=np.uint8),
        scroll3=scroll3 if scroll3 is not None else np.full((1, 32, 32), 15, dtype=np.uint8),
    )


def _sampled_session(attr: int, code_word: int, frame_palettes: list[int]):
    """One :gfxram sample at frame 1 showing tile (0, 0) of scroll2 in a 16x16 screen."""
    gfxram = np.zeros(capcom_cps2.GFXRAM_SIZE, dtype=np.uint8)
    gfxram.view(">u2")[0:2] = (code_word, attr)
    regs = np.zeros(0x40, dtype=np.uint8)
    words = regs.view(">u2")
    words[8] = 0x3c0  # scroll2 x: screen origin 0x40 lands on map pixel 0
    words[9] = 0x3f0  # scroll2 y: screen origin 0x10 lands on map pixel 0
    words[0x22 // 2] = 0x04  # video control: scroll2 enabled
    cps_b = np.zeros((len(frame_palettes), 0x40), dtype=np.uint8)
    cps_b[:, :].view(">u2")[:, capcom_cps2.LAYER_CONTROL_OFFSET // 2] = 0x04
    frames = [{"frame": index + 1, "pal": palette} for index, palette in enumerate(frame_palettes)]

    def sampled(tag):
        data = {":gfxram": gfxram, ":cps_a_regs": regs}[tag]
        return np.array([1]), data[None, :]

    return SimpleNamespace(
        path=Path("19xx_test"),
        manifest={
            "screen": {"width": 16, "height": 16},
            "sampled_frame_shares": [{"tag": ":gfxram"}, {"tag": ":cps_a_regs"}],
        },
        frames=frames,
        nframes=len(frames),
        has_share=lambda tag: tag == ":cps_b_regs",
        share_frames=lambda tag: cps_b,
        sampled_share_frames=sampled,
    )


class Cps2TilemapSheetTests(unittest.TestCase):
    def test_scroll1_elements_keep_left_and_right_halves_apart(self):
        left = np.zeros((0x20002, 8, 8), dtype=np.uint8)
        right = np.ones((0x20002, 8, 8), dtype=np.uint8)
        graphics = Cps2TileGraphics(left, right, np.zeros((1, 16, 16), np.uint8), np.zeros((1, 32, 32), np.uint8))

        self.assertEqual(cps2_tilemaps.element_index(1, 0x20001, 0), 2)
        self.assertEqual(cps2_tilemaps.element_index(1, 0x20001, 1), 3)
        self.assertEqual(int(cps2_tilemaps.element_pixels(graphics, 1, 2)[0, 0]), 0)
        self.assertEqual(int(cps2_tilemaps.element_pixels(graphics, 1, 3)[0, 0]), 1)

    def test_usage_counts_visible_tiles_with_the_palette_of_the_next_frame(self):
        scroll2 = np.full((0x10001, 16, 16), 15, dtype=np.uint8)
        scroll2[0x10000, 3, 3] = 1
        session = _sampled_session(attr=0x23, code_word=0, frame_palettes=[0, 1])

        usage = cps2_tilemaps.collect_tilemap_usage([session], [{0: 0, 1: 5}], _graphics(scroll2=scroll2))

        self.assertEqual(usage.samples, 1)
        self.assertEqual(usage.counts[2], Counter({(0, 3, 5): 1}))
        self.assertEqual(usage.counts[1], Counter())
        self.assertEqual(usage.counts[3], Counter())

    def test_usage_ignores_blank_and_out_of_range_tiles(self):
        blank = np.full((0x10001, 16, 16), 15, dtype=np.uint8)
        session = _sampled_session(attr=0, code_word=0, frame_palettes=[0, 0])
        self.assertEqual(
            cps2_tilemaps.collect_tilemap_usage([session], [{0: 0}], _graphics(scroll2=blank)).counts[2],
            Counter(),
        )
        out_of_range = _sampled_session(attr=0, code_word=0x0005, frame_palettes=[0, 0])
        self.assertEqual(
            cps2_tilemaps.collect_tilemap_usage([out_of_range], [{0: 0}], _graphics(scroll2=blank)).counts[2],
            Counter(),
        )

    def test_layer_sheet_shows_observed_blocks_with_unseen_tiles_framed_and_variants(self):
        scroll3 = np.full((0x4200, 32, 32), 15, dtype=np.uint8)
        scroll3[0x4105] = 1
        scroll3[0x4106] = 1
        palettes = np.zeros((2, 0x800), dtype=np.uint32)
        pen = (capcom_cps2.TILEMAP_COLOR_BASE[3] + 2) * capcom_cps2.COLOR_GRANULARITY + 1
        palettes[0, pen] = 0xff112233
        palettes[1, pen] = 0xff445566
        usage = Counter({(0x105, 2, 0): 3, (0x105, 2, 1): 1})

        main, variants, stats = cps2_tilemaps.build_layer_sheets(
            _graphics(scroll3=scroll3), 3, usage, palettes, "19XX", scale=1
        )

        panel = main.panels[0]
        self.assertEqual(stats["blocks_shown"], 1)
        self.assertEqual(panel.row_labels[0], "0100")
        self.assertEqual(len(panel.cells), 256)
        observed, unseen = panel.cells[5], panel.cells[6]
        self.assertIsNone(observed.border)
        self.assertEqual(int(observed.img[0, 0]), 0xff112233)
        self.assertEqual(unseen.border, HIGHLIGHT)
        self.assertTrue(all(cell.img is None for index, cell in enumerate(panel.cells) if index not in (5, 6)))
        self.assertEqual(stats["elements_unseen_in_blocks"], 1)
        vpanel = variants.panels[0]
        self.assertEqual(vpanel.row_labels, ["0105"])
        self.assertEqual([cell.caption for cell in vpanel.cells], ["*c2 P0", "c2 P1"])

    def test_prefer_stable_palettes_falls_back_when_only_transient_palettes_were_seen(self):
        options = [(5, 2, 7), (1, 2, 8)]
        palette = lambda option: option[2]  # noqa: E731

        self.assertEqual(cps2_tilemaps.prefer_stable_palettes(options, {8}, palette), [(1, 2, 8)])
        self.assertEqual(cps2_tilemaps.prefer_stable_palettes(options, {9}, palette), options)
        self.assertEqual(cps2_tilemaps.prefer_stable_palettes(options, None, palette), options)

    def test_layer_sheet_drops_fade_variants_but_keeps_fade_only_tiles(self):
        scroll3 = np.full((0x4200, 32, 32), 15, dtype=np.uint8)
        scroll3[0x4105] = 1
        scroll3[0x4106] = 1
        palettes = np.zeros((3, 0x800), dtype=np.uint32)
        pen = (capcom_cps2.TILEMAP_COLOR_BASE[3] + 2) * capcom_cps2.COLOR_GRANULARITY + 1
        palettes[0, pen] = 0xff112233  # stable
        palettes[1, pen] = 0xff080808  # fade step
        palettes[2, pen] = 0xff040404  # fade step
        usage = Counter({(0x105, 2, 0): 1, (0x105, 2, 1): 5, (0x106, 2, 2): 1})

        main, variants, stats = cps2_tilemaps.build_layer_sheets(
            _graphics(scroll3=scroll3), 3, usage, palettes, "19XX", scale=1, stable_palettes={0}
        )

        cells = main.panels[0].cells
        self.assertEqual(int(cells[5].img[0, 0]), 0xff112233)
        self.assertEqual(int(cells[6].img[0, 0]), 0xff040404)
        self.assertIsNone(cells[6].border)
        self.assertIsNone(variants)
        self.assertEqual(stats["elements_with_variants"], 0)
        self.assertEqual(stats["elements_seen_only_with_transient_palettes"], 1)

    def test_usage_records_the_level_of_the_sampled_frame(self):
        scroll2 = np.full((0x10001, 16, 16), 15, dtype=np.uint8)
        scroll2[0x10000, 3, 3] = 1
        session = _sampled_session(attr=0x03, code_word=0, frame_palettes=[0, 0])

        usage = cps2_tilemaps.collect_tilemap_usage(
            [session], [{0: 0}], _graphics(scroll2=scroll2), [np.array([4, 5])]
        )

        self.assertEqual(usage.levels[2], {0: 4})  # sample at frame 1 = index 0 -> level 4

    def test_layer_sheet_for_one_level_shows_only_its_blocks_and_variants(self):
        scroll3 = np.full((0x4300, 32, 32), 15, dtype=np.uint8)
        scroll3[0x4105] = 1
        scroll3[0x4205] = 1
        palettes = np.zeros((2, 0x800), dtype=np.uint32)
        pen = (capcom_cps2.TILEMAP_COLOR_BASE[3] + 2) * capcom_cps2.COLOR_GRANULARITY + 1
        palettes[0, pen] = 0xff112233
        palettes[1, pen] = 0xff445566
        usage = Counter({(0x105, 2, 0): 1, (0x205, 2, 0): 1, (0x205, 2, 1): 1})

        main, variants, stats = cps2_tilemaps.build_layer_sheets(
            _graphics(scroll3=scroll3), 3, usage, palettes, "19XX level 2", scale=1, selected={0x105}
        )

        self.assertEqual(main.panels[0].row_labels[0], "0100")
        self.assertEqual(stats["blocks_shown"], 1)
        self.assertEqual(stats["elements_observed"], 1)
        self.assertIsNone(variants)  # the tile with variants (0x205) belongs to another level
        self.assertIn("level 2", main.panels[0].title)

    def test_layer_without_observations_has_no_sheet(self):
        main, variants, stats = cps2_tilemaps.build_layer_sheets(
            _graphics(), 2, Counter(), np.zeros((1, 0x800), np.uint32), "19XX", scale=1
        )

        self.assertIsNone(main)
        self.assertIsNone(variants)
        self.assertEqual(stats["elements_observed"], 0)


if __name__ == "__main__":
    unittest.main()
