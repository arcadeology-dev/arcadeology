import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import environment  # noqa: F401  (Italian interface and the profiles of tests/fixtures)
import numpy as np
from PIL import Image

from pysg import map_overview, maps, orientation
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

    def test_a_passing_text_does_not_take_the_level_as_its_background(self):
        text = [LayerSample(sample.frame, sample.x, 0, sample.cells, DAY, 2)
                for sample in screens(lambda c, r: ("text", c, r), range(0, 200, 40))]
        zones, _ = maps.find_zones({1: text, 2: screens(street, range(0, 4000, 160))},
                                   {1: 16, 2: 16}, {1: PERIOD, 2: PERIOD})
        self.assertEqual([[piece.layer for piece in zone.pieces] for zone in zones], [[1], [2]])

    def test_fixed_screens_are_left_out(self):
        self.assertEqual(maps.find_zones({2: screens(street, [0] * 10)}, {2: SIZE}, {2: PERIOD}), ([], 1))

    def test_a_fixed_screen_shown_for_long_is_a_place_of_the_game(self):
        zones, fixed = maps.find_zones({2: screens(street, [0] * 2000)}, {2: SIZE}, {2: PERIOD})
        self.assertEqual((len(zones), fixed), (1, 0))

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



class OverviewTest(unittest.TestCase):
    @staticmethod
    def zone(main_xs, back_xs):
        front, = pieces_of(screens(lambda c, r: ("street", c, r) if r > 8 else None, main_xs, depth=2))
        back, = pieces_of(screens(lambda c, r: ("sky", c, r), back_xs, depth=1), layer=3)
        return maps.Zone(front, [back], [back])

    @staticmethod
    def draw(tower):
        """The street is plain; the background has one tower, 32 pixels wide, at `tower`."""
        def picture(piece):
            left, top, right, bottom = piece.bounds
            out = np.zeros((bottom - top, right - left), np.uint32)
            if piece.layer == 2:
                out[9 * SIZE:] = 0xFF808080
            else:
                out[:] = 0xFF0000FF
                noise = np.random.default_rng(1).integers(0, 1 << 24, (100, 32)).astype(np.uint32) | 0xFF000000
                out[20:120, tower - left:tower - left + 32] = noise
            return out
        return picture

    def test_a_thing_in_the_background_is_drawn_once_and_whole(self):
        zone = self.zone(range(0, 961, 32), range(0, 481, 16))      # the background at half the speed
        picture, _ = map_overview.overview(zone, 320, 224, self.draw(400))
        tower = (picture[20:120] != 0xFF0000FF).any(axis=0)
        self.assertEqual(int(tower.sum()) % 32, 0)                  # never cut...
        self.assertLessEqual(int(tower.sum()), 64)                  # ...nor repeated at every screen (15 of them)

    def test_a_map_that_scrolls_both_ways_is_not_a_strip(self):
        zone = self.zone(range(0, 481, 32), range(0, 241, 16))
        zone.main.places[0, 99] = 0, 400
        self.assertIsNone(map_overview.overview(zone, 320, 224, self.draw(300)))

    def test_repeated_stretches_are_shortened(self):
        rows = np.random.default_rng(2).integers(1, 1 << 32, (900, 50), dtype=np.uint32)
        loop = rows[304:404]
        long = np.concatenate([rows[:304], *[loop] * 12, rows[404:]])
        picture, removed = map_overview.shorten(long, 224)
        self.assertEqual(removed, 900)
        np.testing.assert_array_equal(picture, np.concatenate([rows[:304], *[loop] * 3, rows[404:]]))
        self.assertEqual(map_overview.shorten(rows, 224)[1], 0)

    def test_borders_with_only_a_fragment_are_removed(self):
        picture = np.zeros((400, 300), np.uint32)
        picture[50:350, 40:280] = 1
        picture[390:, :20] = 2
        self.assertEqual(map_overview.trim(picture).shape, (300, 240))


class OrientationTest(unittest.TestCase):
    def test_the_manifest_or_mame_tell_how_the_monitor_is_mounted(self):
        nowhere = Path("no_mame_here")
        self.assertEqual(orientation.session_rotation({"screen": {"orientation": "rot270"}}, nowhere), 270)
        self.assertIsNone(orientation.session_rotation({"setname": "19xx", "screen": {}}, nowhere))
        text = ('<machine name="19xxj"><display rotate="90"/></machine>'
                '<machine name="19xx"><display tag="screen" rotate="270" width="384"/></machine>')
        self.assertEqual(orientation.rotation_from_listxml(text, "19xx"), 270)
        self.assertIsNone(orientation.rotation_from_listxml(text, "gng"))

    def test_rot270_brings_the_right_side_to_the_top(self):
        picture = np.array([[1, 2, 3], [4, 5, 6]])
        self.assertEqual(orientation.turn(picture, 270).tolist(), [[3, 6], [2, 5], [1, 4]])
        self.assertEqual(orientation.turn(picture, 90).tolist(), [[4, 1], [5, 2], [6, 3]])
        self.assertEqual(orientation.turn(picture, 0).tolist(), picture.tolist())


class MapPanelTest(unittest.TestCase):
    def test_zones_by_level_with_the_intro_last(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from pysg.map_view import MapPanel

        qt_app = QApplication.instance() or QApplication([])

        def zone(folder, wide):
            return {"zone": 1, "folder": folder, "layers": [
                {"file": f"{folder}/zone1_main.png", "layer": 2, "role": "main", "main": True, "width": wide, "height": 30,
                 "screens": 5, "tiles_match_percent": 100.0}],
                "overview": {"file": f"{folder}/zone1_all.png", "parallax": True}}

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for folder, wide in (("attract", 400), ("level1", 40000)):
                (root / folder).mkdir()
                for name in ("main", "all"):
                    Image.new("RGBA", (wide, 30), (200, 0, 0, 255)).save(root / folder / f"zone1_{name}.png")
            (root / "maps_report.json").write_text(json.dumps(
                {"zones": [zone("attract", 400), zone("level1", 40000)], "sessions_without_start": ["old"]}))
            panel = MapPanel()
            panel.resize(900, 400)
            panel.show()
            panel.load(root)
            names = [panel.zones.topLevelItem(i).text(0) for i in range(panel.zones.topLevelItemCount())]
            self.assertEqual(names, ["level1", "attract"])
            self.assertEqual(panel.current_path, root / "level1" / "zone1_all.png")
            self.assertIn("versione precedente", panel.info.text())
            qt_app.processEvents()
            bar = panel.view.horizontalScrollBar()
            bar.setValue(bar.maximum())             # beyond the 32767 pixels of a widget
            shown = panel.view.viewport().grab().toImage()
            self.assertEqual(shown.pixelColor(shown.width() // shown.devicePixelRatio() - 5, 10).name(), "#c80000")
            panel.zoom.setCurrentIndex(panel.zoom.count() - 1)
            self.assertEqual(bar.maximum(), 0)
            panel.load(root / "missing", available=False)
            self.assertIn("CPS-1", panel.info.text())
            panel.close()


if __name__ == "__main__":
    unittest.main()
