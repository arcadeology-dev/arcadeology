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


def cliff_vram(index):
    """A street 10 tiles high; the top of a cliff on the columns 20-25 of the map is drawn with sprites of its own, that
    the game lists from the left or from the right."""
    vram, x = np.zeros(ng.VRAM_WORDS, np.uint16), index * SPEED
    for column in range(x // 16, (x + ng.SCREEN_WIDTH) // 16 + 1):
        put_column(vram, FIRST + column % RING, column * 16 - x, 64, [level(column, row) for row in range(10)])
    shown = [column for column in range(20, 26) if -16 < column * 16 - x < ng.SCREEN_WIDTH]
    for place, column in enumerate(shown[::-1] if index % 2 else shown):
        put_column(vram, 100 + place, column * 16 - x, 32, [400 + column, 440 + column])
    return vram


def make_source(vram, colours):
    sprites = np.random.default_rng(1).integers(1, 16, (512, 16, 16), np.uint8)
    sprites[0] = 0
    state = SimpleNamespace(vram=vram, has=lambda index: index in vram, active_palette=colours,
                            values={ng.ITEM_FIXED_LAYER_SOURCE: np.ones(FRAMES, int),
                                    ng.ITEM_SCREEN_SHADOW: np.zeros(FRAMES, int)})
    session = SimpleNamespace(nframes=FRAMES, manifest={"screen": {"refresh": 5.0}})         # 5 "seconds" = 3 samples
    with mock.patch.object(ng, "NeoGeoSessionFrames", return_value=state):
        return NeoGeoLayers([session], SimpleNamespace(sprites=sprites))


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
        palette = np.arange(ng.PALETTE_BANK_WORDS, dtype=np.uint16) * 13
        cls.source = make_source(cls.vram, lambda index: palette)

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

    def test_scenery_with_sprites_of_its_own_and_a_sunset(self):
        day = np.arange(ng.PALETTE_BANK_WORDS, dtype=np.uint16) * 13
        dusk = day[::-1].copy()
        source = make_source({index: cliff_vram(index) for index in range(4, FRAMES, 5)},
                             lambda index: day if index < 250 else dusk)
        zones, _ = maps.find_zones(maps.collect(source, source.frames()), source.tile_sizes, source.periods)
        main = zones[0].main
        codes = {tile & 0xFFFFF for tile in main.main_tiles().values() if tile is not None and tile & 0xFFFFF >= 400}
        self.assertEqual(codes, {first + column for first in (400, 440) for column in range(20, 26)})
        picture = source.draw(main)
        self.assertGreater(maps.match(main, picture, source.screen), 0.999)     # a cliff just coming in
        one = ng.palette_rgb(day)[16:32]                                            # the same colours everywhere
        kept = {int(r) << 16 | int(g) << 8 | int(b) for r, g, b in one}
        self.assertTrue(set((picture[picture != 0] & 0xFFFFFF).tolist()) <= kept)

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
