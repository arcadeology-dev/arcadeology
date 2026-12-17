import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import environment  # noqa: F401  (Italian interface and the profiles of tests/fixtures)
import numpy as np
from PIL import Image

from pysg import map_overview, maps, orientation
from pysg.__main__ import place_of_zone, play_spans, play_start_index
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

    def test_a_corridor_that_repeats_is_joined_when_one_piece_lies_inside_the_other(self):
        corridor = lambda column, row: ("wall", column % 3, row)
        one, other = (pieces_of(screens(corridor, range(0, end, 96), session=number))[0]
                      for number, end in enumerate((1500, 900)))
        self.assertEqual(len(maps.join_pieces([other, one])), 1)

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
        half = np.frombuffer(DAY, np.uint32).copy()
        half[::2] = 0                                                   # 0 = colours not used in that stretch
        self.assertFalse(maps.is_fade(DAY, half.tobytes()))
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
        # a console: Start goes through the title and the menus, later it pauses the game
        console = [0] * 50 + [1] * 3 + [0] * 300 + [1] * 3 + [0] * 900 + [1] + [0] * 40
        self.assertEqual(play_start_index(session(console)), 353)



    def test_planes_of_another_shape_and_tiles_cut_by_the_edge(self):
        # a plane 512 x 256 pixels that scrolls down past its end; the last rows of the screen are not whole tiles
        samples = []
        for number, y in enumerate(range(0, 900, 20)):
            rows = range(-(-y // SIZE), (y + 224) // SIZE)
            samples.append(LayerSample((0, number), 0, y % 256, {(c, r - y // 256 * 16): ("rock", c, r % 32, r // 32)
                                                                for c in range(20) for r in rows}, DAY, 1, (512, 256)))
        piece, = pieces_of(samples)
        self.assertEqual(piece.places[0, 44], (0, 880))
        area, seen = maps.on_map(-4, 10, 320, 224, (200, 320))
        self.assertEqual((area, seen), (np.s_[10:200, 0:316], np.s_[0:190, 4:320]))

    def test_what_hides_the_layers_is_neither_map_nor_error(self):
        piece, = pieces_of(screens(lambda c, r: ("street", c, r), range(0, 320, 16)))
        picture = np.full((224, 640), 0xFF204060, np.uint32)
        scores = np.zeros((224, 320), bool)
        scores[:32] = True
        real = np.where(scores, 0, 0xFF204060).astype(np.uint32)
        self.assertLess(maps.match(piece, picture, lambda frame, colours: real), 1)
        self.assertEqual(maps.match(piece, picture, lambda frame, colours: real, lambda frame: scores), 1)
        whole = maps.mosaic(maps.Zone(piece, [], []), 320, 224, lambda frame, colours: real * 0, lambda frame: scores,
                            0xFF5790FF)
        self.assertFalse(whole[:32].any())
        self.assertTrue((whole[32:, :600] == 0xFF5790FF).all())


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
        picture, recipe, pieces = map_overview.overview(zone, 320, 224, self.draw(400))
        tower = (picture[20:120] != 0xFF0000FF).any(axis=0)
        self.assertEqual(int(tower.sum()) % 32, 0)                  # never cut...
        self.assertLessEqual(int(tower.sum()), 64)                  # ...nor repeated at every screen (15 of them)
        # the same picture from the recipe saved for the Maps tab, and the background alone in the same place
        parts = [self.draw(400)(piece) for piece in pieces]
        saved = json.loads(json.dumps(recipe))
        np.testing.assert_array_equal(map_overview.compose(saved, parts), picture)
        back = map_overview.compose(saved, parts, {number for number, piece in enumerate(pieces) if piece.layer == 3})
        self.assertEqual(back.shape, picture.shape)
        self.assertFalse((back == 0xFF808080).any())
        np.testing.assert_array_equal(back[:120], picture[:120])

    def test_a_map_that_scrolls_both_ways_is_not_a_strip(self):
        zone = self.zone(range(0, 481, 32), range(0, 241, 16))
        zone.main.places[0, 99] = 0, 400
        self.assertIsNone(map_overview.overview(zone, 320, 224, self.draw(300)))

    def test_repeated_stretches_are_shortened(self):
        rows = np.random.default_rng(2).integers(1, 1 << 32, (900, 50), dtype=np.uint32)
        loop = rows[304:404]
        long = np.concatenate([rows[:304], *[loop] * 12, rows[404:]])
        kept = map_overview.shorten(long, 224)
        self.assertEqual(len(kept), 2)
        picture = np.concatenate([long[first:last] for first, last in kept])
        np.testing.assert_array_equal(picture, np.concatenate([rows[:304], *[loop] * 3, rows[404:]]))
        self.assertEqual(map_overview.shorten(rows, 224), [[0, len(rows)]])

    def test_borders_with_only_a_fragment_are_removed(self):
        picture = np.zeros((400, 300), np.uint32)
        picture[50:350, 40:280] = 1
        picture[390:, :20] = 2
        self.assertEqual(map_overview.trim(picture), [50, 350, 40, 280])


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

    def test_boxes_and_points_follow_the_turned_picture(self):
        picture = np.arange(12).reshape(3, 4)               # 4 wide, 3 high
        for degrees in (0, 90, 180, 270):
            turned = orientation.turn(picture, degrees)
            self.assertEqual(orientation.turn_size((4, 3), degrees), turned.shape[::-1])
            x, y, w, h = orientation.turn_box((1, 0, 2, 1), (4, 3), degrees)
            self.assertEqual(sorted(turned[y:y + h, x:x + w].ravel()), [1, 2])
            for y in range(turned.shape[0]):
                for x in range(turned.shape[1]):
                    left, top = orientation.unturn_point(x, y, (4, 3), degrees)
                    self.assertEqual(picture[top, left], turned[y, x])


class GamePhaseTest(unittest.TestCase):
    def spans(self, levels, start=100):
        session = SimpleNamespace(nframes=len(levels), manifest={})
        with mock.patch("pysg.__main__.play_start_index", return_value=start):
            return play_spans(session, np.array(levels))

    def test_the_game_is_over_when_the_level_number_goes_back(self):
        # the demo's number just after Start, two levels, then the title and the demo again
        self.assertEqual(self.spans([2] * 150 + [1] * 1000 + [2] * 1000 + [1] * 700 + [3] * 700), [(100, 2150)])
        self.assertEqual(self.spans([1] * 1000 + [2] * 1000 + [1] * 30 + [3] * 1000), [(100, 3030)])    # a jump

    def test_a_tutorial_before_the_first_level_is_part_of_the_game(self):
        with mock.patch.dict("pysg.__main__.LEVEL_NAMES", {8: "tutorial"}):
            self.assertEqual(self.spans([8] * 1000 + [1] * 1000), [(100, 2000)])

    def test_places_go_to_their_level_the_attract_or_the_interludes(self):
        levels = [np.repeat([1, 2, 3], 100)] * 2
        spans = [[(50, 250)], None]
        self.assertEqual(place_of_zone([(0, 120), (0, 130), (0, 60)], spans, levels), 2)
        self.assertEqual(place_of_zone([(0, 10), (0, 260)], spans, levels), 99)
        self.assertEqual(place_of_zone([(0, 10), (1, 10)], spans, levels), 99)      # the session that knows decides
        self.assertEqual(place_of_zone([(1, 10)], spans, levels), 1)
        self.assertEqual(place_of_zone([(0, 60), (0, 120), (0, 220)], spans, levels), "interludes")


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
            self.assertEqual(panel.zoom.currentData(), "200%")
            panel.view.zoom_step.emit(1)
            self.assertEqual((panel.zoom.currentData(), panel.view.scale), ("300%", 3.0))
            panel.zoom.setCurrentIndex(panel.zoom.count() - 1)
            self.assertEqual(bar.maximum(), 0)
            panel.view.zoom_step.emit(-1)                       # nothing smaller than the whole map
            self.assertEqual(panel.view.factor, None)
            panel.view.zoom_step.emit(1)
            self.assertEqual(panel.zoom.currentData(), "50%")
            self.check_branches(panel.zones)
            panel.load(root / "missing", available=False)
            self.assertIn("CPS-1", panel.info.text())
            panel.close()

    def check_branches(self, tree):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        branch = tree.topLevelItem(1)
        tree.collapseItem(branch)
        where = tree.visualItemRect(branch).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=where)
        self.assertTrue(branch.isExpanded())
        QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=where)
        self.assertTrue(branch.isExpanded())

    def test_the_layers_of_an_overview_can_be_switched_off(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from pysg.map_view import MapPanel

        qt_app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # a turned monitor: the files are upright (30 wide, 60 high), the recipe is in video memory coordinates
            back = Image.new("RGBA", (30, 60), (0, 0, 200, 255))
            front = Image.new("RGBA", (30, 60), (0, 0, 0, 0))
            front.paste((200, 0, 0, 255), (0, 40, 30, 60))
            whole = back.copy()
            whole.alpha_composite(front)
            for name, image in (("main", front), ("background", back), ("all", whole)):
                image.save(root / f"z_{name}.png")
            layers = [{"file": f"z_{role}.png", "layer": number, "role": role, "main": role == "main", "width": 30,
                       "height": 60, "screens": 5, "tiles_match_percent": 100.0}
                      for number, role in ((2, "main"), (3, "background"))]
            (root / "maps_report.json").write_text(json.dumps({"rotation": 270, "zones": [
                {"zone": 1, "layers": layers, "overview": {"file": "z_all.png", "parallax": True}}]}))
            (root / "maps_layers.json").write_text(json.dumps({"z_all.png": {
                "axis": 0, "size": [60, 30], "stretches": [[0, 60, [[0, 0], [0, 0]]]], "box": [0, 60, 0, 30],
                "keep": [[0, 60]], "pieces": [{"layer": 3, "main": False, "crop": [0, 30], "file": "z_background.png"},
                                              {"layer": 2, "main": True, "crop": [0, 30], "file": "z_main.png"}]}}))
            panel = MapPanel()
            panel.load(root)
            self.assertEqual([box.text() for box in panel.layer_boxes.values()],
                             ["Strato principale (scroll 2)", "Sfondo (scroll 3)"])

            def colours():
                image = panel.view.image
                return [image.pixelColor(10, y).name() if image.pixelColor(10, y).alpha() else None for y in (10, 50)]

            self.assertEqual(colours(), ["#0000c8", "#c80000"])
            panel.layer_boxes[2].setChecked(False)
            self.assertEqual((panel.view.image.width(), panel.view.image.height()), (30, 60))
            self.assertEqual(colours(), ["#0000c8", "#0000c8"])
            panel.layer_boxes[2].setChecked(True)
            panel.layer_boxes[3].setChecked(False)
            self.assertEqual(colours(), [None, "#c80000"])
            panel.layer_boxes[2].setChecked(False)
            self.assertEqual(colours(), [None, None])
            panel.layer_boxes[2].setChecked(True)
            panel.layer_boxes[3].setChecked(True)
            self.assertEqual(colours(), ["#0000c8", "#c80000"])
            qt_app.processEvents()
            panel.close()


if __name__ == "__main__":
    unittest.main()
