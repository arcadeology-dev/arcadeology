import environment  # noqa: F401  (Italian interface and the profiles of tests/fixtures)
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from pysg import maps
from pysg.__main__ import play_spans
from pysg.boards import snk_neogeo as ng
from pysg.neogeo_maps import Columns, NeoGeoLayers, find_ranges, slot_lines

FIRST, RING = 33, 32            # the sprites the background goes round in
SPEED = 3                       # pixels per frame
FRAMES = 400


def put_column(vram, number, x, y, tiles, zoom_y=0xFF):
    vram[ng.SCB2 + number] = 0x0F00 | zoom_y
    vram[ng.SCB3 + number] = ((0x200 - (y + ng.FIRST_LINE)) & 0x1FF) << 7 | len(tiles)
    vram[ng.SCB4 + number] = (x & 0x1FF) << 7
    for slot, tile in enumerate(tiles):
        vram[(number << 6) + 2 * slot] = tile
        vram[(number << 6) + 2 * slot + 1] = 1 << 8


def level(column, row):
    return 1 + (column * 7 + row * 3) % 97 + (column // 10) % 2 * 100


def screen_vram(index):
    """A street 14 tiles high that scrolls to the right, and a car of 4 columns in front of it."""
    vram, x = np.zeros(ng.VRAM_WORDS, np.uint16), index * SPEED
    for column in range(x // 16, (x + ng.SCREEN_WIDTH) // 16 + 1):
        put_column(vram, FIRST + column % RING, column * 16 - x, 0, [level(column, row) for row in range(14)])
    for part in range(4):
        put_column(vram, 100 + part, 50 + index % 90 + 16 * part, 100, [300 + part] * 3)
    return vram


class NeoGeoMapsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vram = {index: screen_vram(index) for index in range(4, FRAMES, 5)}
        sprites = np.random.default_rng(1).integers(1, 16, (512, 16, 16), np.uint8)
        sprites[0] = 0
        palette = np.arange(ng.PALETTE_BANK_WORDS, dtype=np.uint16) * 13
        state = SimpleNamespace(vram=cls.vram, has=lambda index: index in cls.vram, active_palette=lambda index: palette,
                                values={ng.ITEM_FIXED_LAYER_SOURCE: np.ones(FRAMES, int),
                                        ng.ITEM_SCREEN_SHADOW: np.zeros(FRAMES, int)})
        session = SimpleNamespace(nframes=FRAMES, manifest={"screen": {"refresh": 5.0}})     # 5 "seconds" = 3 samples
        with mock.patch.object(ng, "NeoGeoSessionFrames", return_value=state):
            cls.source = NeoGeoLayers([session], SimpleNamespace(sprites=sprites))

    def test_the_sprites_of_the_background_are_found(self):
        self.assertEqual(self.source.ranges, [(FIRST, FIRST + RING - 1)])
        self.assertEqual(find_ranges([Columns(np.zeros(ng.VRAM_WORDS, np.uint16))] * 50), [])

    def test_the_street_is_put_together_and_matches_the_screens(self):
        samples = maps.collect(self.source, self.source.frames())
        zones, fixed = maps.find_zones(samples, self.source.tile_sizes, self.source.periods)
        self.assertEqual((len(zones), fixed), (1, 0))
        main = zones[0].main
        self.assertEqual(main.travel, (self.source.frames()[-1][1] - 4) * SPEED)
        codes = [tile & 0xFFFFF for tile in main.main_tiles().values() if tile is not None]
        self.assertTrue(all(code < 300 for code in codes))                          # the car is not scenery
        self.assertEqual(maps.match(main, self.source.draw(main), self.source.screen), 1)

    def test_shrunk_and_unseen_columns_are_left_out(self):
        vram = np.zeros(ng.VRAM_WORDS, np.uint16)
        put_column(vram, 5, 100, 20, [1, 2])
        put_column(vram, 6, 116, 20, [1, 2], zoom_y=0x80)
        put_column(vram, 7, 350, 20, [1, 2])
        put_column(vram, 8, -8, -96, [1] * 32)
        columns = Columns(vram)
        self.assertEqual(list(zip(columns.numbers, columns.xs, columns.ys, columns.rows)), [(5, 100, 20, 2), (8, -8, 416, 32)])
        lines = slot_lines(columns.ys)[1]
        self.assertEqual((lines[0], lines[5], lines[6]), (416, 496, 0))         # comes back from the top

    def test_the_bios_tells_the_game_from_the_demo(self):
        mode = np.array([0, 1, 2, 2, 2, 1, 2, 2], np.uint8)
        session = SimpleNamespace(nframes=8, manifest={"frame_reads": [{"tag": "user_mode"}]},
                                  read_frames=lambda tag: mode[:, None])
        self.assertEqual(play_spans(session, None), [(2, 5), (6, 8)])


if __name__ == "__main__":
    unittest.main()
