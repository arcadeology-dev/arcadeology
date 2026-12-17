import unittest
from pathlib import Path
from types import SimpleNamespace

import environment  # noqa: F401  (Italian interface and the profiles of tests/fixtures)
import numpy as np

from pysg import maps
from pysg.__main__ import play_start_index
from pysg.maps import LayerSample

SIZE, PERIOD = 16, 1024
DAY = np.array([0xFF8040C0, 0xFF204060, 0xFFFFFFFF], np.uint32).tobytes()
DUSK = np.array([0xFF402060, 0xFF102030, 0xFF7F7F7F], np.uint32).tobytes()
OTHER = np.array([0xFF2080C0, 0xFF60F010, 0xFF00FF00], np.uint32).tobytes()


def screens(level, xs, session=0, first=0, wide=20, high=14, palette=DAY, depth=1):
    """Samples of a layer whose window scrolls over `level(column, row)`; columns repeat every 64 tiles in memory."""
    result = []
    for number, x in enumerate(xs):
        cells = {(x // SIZE % 64 + column, row): level(x // SIZE + column, row)
                 for column in range(wide) for row in range(high)}
        result.append(LayerSample((session, first + number), x % PERIOD, 0, cells, palette, depth))
    return result


def street(column, row):
    return ("street", column, row)


def pieces_of(samples, layer=2):
    return maps.build_pieces(samples, layer, SIZE, PERIOD)


class MapsTest(unittest.TestCase):
    def test_a_level_longer_than_video_memory_is_one_piece(self):
        piece, = pieces_of(screens(street, range(0, 3200, 160)))
        self.assertEqual(piece.bounds, (0, 0, 3040 + 320, 14 * SIZE))
        self.assertEqual(piece.main_tiles()[200, 3], street(200, 3))
        self.assertEqual(piece.steadiness, 1.0)

    def test_another_room_starts_a_new_piece(self):
        found = pieces_of(screens(street, range(0, 800, 80))
                          + screens(lambda c, r: ("room", c, r), range(0, 800, 80), first=10))
        self.assertEqual(len(found), 2)

    def test_the_same_place_in_two_sessions_is_joined(self):
        found = pieces_of(screens(street, range(0, 800, 80))) + pieces_of(screens(street, range(480, 1280, 80), 1))
        piece, = maps.join_pieces(found)
        self.assertEqual(piece.bounds[2] - piece.bounds[0], 1200 + 320)

    def test_a_plain_sky_is_not_taken_for_the_same_place(self):
        found = pieces_of(screens(lambda c, r: "sky", range(0, 800, 80))) * 2
        self.assertIsNone(maps.find_place(*found))

    def test_scores_are_left_out_and_the_front_layer_is_the_main_one(self):
        scores = [LayerSample(sample.frame, 0, 0, {place: "bar" if place[1] == 0 else None for place in sample.cells},
                              DAY, 2) for sample in screens(street, [0] * 10)]
        samples = {1: scores, 2: screens(street, range(0, 1600, 160)),
                   3: screens(lambda c, r: ("sky", c, r), range(0, 200, 20), depth=0)}
        zones, fixed = maps.find_zones(samples, {1: 16, 2: 16, 3: 16}, dict.fromkeys((1, 2, 3), PERIOD))
        self.assertEqual((len(zones), fixed), (1, 0))
        self.assertEqual([piece.layer for piece in zones[0].pieces], [2, 3])
        self.assertTrue(zones[0].parallax())

    def test_fixed_screens_are_left_out(self):
        self.assertEqual(maps.find_zones({2: screens(street, [0] * 10)}, {2: SIZE}, {2: PERIOD}), ([], 1))

    def test_fades_take_the_full_colours_and_new_colours_do_not(self):
        self.assertTrue(maps.is_fade(DUSK, DAY))
        self.assertFalse(maps.is_fade(OTHER, DAY))
        piece, = pieces_of(screens(street, range(0, 480, 160), palette=DUSK)
                           + screens(street, range(480, 1600, 160), first=3))
        self.assertEqual({palette for _, palette in piece.picture().values()}, {DAY})

    def test_the_game_starts_at_the_first_start_after_a_coin(self):
        def session(values):
            return SimpleNamespace(path=Path("missing"),
                                   manifest={"frame_reads": [{"tag": "buttons"}]},
                                   read_frames=lambda tag: np.array(values, np.uint8)[:, None])
        self.assertEqual(play_start_index(session([0, 1, 0, 2, 0, 1, 1])), 5)
        self.assertEqual(play_start_index(session([0, 0, 1, 0])), 2)
        self.assertEqual(play_start_index(session([0, 0, 2, 0])), 4)        # a demo: all of it


if __name__ == "__main__":
    unittest.main()
