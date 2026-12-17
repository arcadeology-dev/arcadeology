import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pysg import sprite_fixes as fixes
from pysg.boards import capcom_cps1 as cps1
from pysg.layout import Cell, Panel, Sheet, render_sheet
from pysg.results_view import SpritePanel


def entry(index, x, y, code, color=3, flip=False):
    """A 16x16 sprite list entry."""
    return cps1.Cps1Sprite(index, x, y, code, color | (0x20 if flip else 0)), [(code, x, y)]


def pose(group):
    return fixes.normalized(fixes.group_tiles(group, bool))


def codes(groups):
    return [[tiles[0][0] for _, tiles in group] for group in groups]


class SpriteFixerTest(unittest.TestCase):
    def apply(self, corrections, groups):
        self.fixer = fixes.SpriteFixer(corrections, bool)       # tile 0 = empty
        return self.fixer.apply(groups)

    def two(self, x=50, flip=False):
        """Two characters of two tiles each in one object."""
        places = [(0, 0, 1), (0, 16, 2), (24, 0, 3), (24, 16, 4)]
        return [entry(i, x + (24 - dx if flip else dx), 80 + dy, code, flip=flip)
                for i, (dx, dy, code) in enumerate(places)]

    def test_split_also_works_moved_and_mirrored(self):
        fix = fixes.split_fix(pose(self.two()), [0, 0, 1, 1])
        for group in (self.two(), self.two(200), self.two(200, flip=True)):
            self.assertEqual(codes(self.apply([fix], [group])), [[1, 2], [3, 4]])
        other = self.two()[:3]
        self.assertEqual(self.apply([fix], [other]), [other])
        self.assertEqual(self.fixer.hits, {})

    def test_an_extra_piece_is_left_out_of_the_sprite_only(self):
        fix = fixes.split_fix(pose(self.two()), [0, 0, fixes.REMOVED, fixes.REMOVED])
        alone = [entry(9, 300, 80, 3), entry(10, 300, 96, 4)]       # the same piece elsewhere: kept
        self.assertEqual(codes(self.apply([fix], [self.two(), self.two(200, flip=True), alone])),
                         [[1, 2], [1, 2], [3, 4]])
        self.assertEqual(len(fixes.fix_results(fix)), 1)

    def test_split_needs_two_characters(self):
        with self.assertRaises(ValueError):
            fixes.split_fix(pose(self.two()), [0, 0, 0, 0])

    def test_join_takes_the_parts_at_the_same_distance_only(self):
        body, head, hand = [entry(5, 100, 80, 1)], [entry(2, 104, 64, 2)], [entry(9, 116, 84, 3)]
        tiles = [fixes.group_tiles(group, bool) for group in (body, head, hand)]
        corrections = fixes.join_fixes(tiles[0], tiles[1:])
        self.assertEqual([(fix["dx"], fix["dy"]) for fix in corrections], [(4, -16), (16, 20)])
        self.assertEqual(codes(self.apply(corrections, [head, body, hand])), [[2, 1, 3]])      # drawing order kept
        mirrored = [[entry(2, 96, 64, 2, flip=True)], [entry(5, 100, 80, 1, flip=True)], [entry(9, 84, 84, 3, flip=True)]]
        self.assertEqual(codes(self.apply(corrections, mirrored)), [[2, 1, 3]])
        far = [entry(2, 150, 64, 2)]
        self.assertEqual(codes(self.apply(corrections, [far, body, hand])), [[2], [1], [3]])

    def test_discard_and_order(self):
        split = fixes.split_fix(pose(self.two()), [0, 0, 1, 1])
        drop = fixes.discard_fix(pose(self.two()[2:]))          # a piece made by the first correction
        self.assertEqual(codes(self.apply([split, drop], [self.two(), self.two(200)])), [[1, 2], [1, 2]])
        self.assertEqual(self.fixer.hits, {0: 2, 1: 2})
        self.assertEqual(len(self.apply([drop, split], [self.two()])), 2)

    def test_the_board_draws_a_join_with_parts_flipped_differently(self):
        board = cps1.Cps1Board(SimpleNamespace(layer_control=0))
        board.empty_code = 0
        body, hand = entry(0, 100, 80, 1), entry(1, 116, 80, 2, flip=True)
        sprite = board._descriptor([body, hand])
        self.assertEqual(sprite.parts, ((0, 0, 0, 0), (16, 0, 0, 1)))
        self.assertEqual(sprite.tile_codes, (1, 2))

    def test_file_round_trip_and_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dino" / "sprite_fixes.json"
            saved = [fixes.split_fix(pose(self.two()), [0, 0, 1, 1]), fixes.discard_fix(((7, 0, 0, 0),))]
            fixes.save_fixes(path, saved)
            self.assertEqual(fixes.load_fixes(path), saved)
            self.assertEqual(fixes.fixes_digest(fixes.load_fixes(path)), fixes.fixes_digest(saved))
            path.write_text('{"fixes": [{"type": "split", "pose": [[1, 0, 0, 0]], "pieces": [0]}]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                fixes.load_fixes(path)
            fixes.save_fixes(path, [])
            self.assertFalse(path.exists())
            self.assertEqual(fixes.load_fixes(path), [])


class CorrectionPanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sprites = self.root / "output"
        self.sprites.mkdir()
        session = SimpleNamespace(path=Path("dino_play"), manifest={"setname": "dino",
                                                                    "screen": {"width": 384, "height": 224}})
        builder = fixes.IndexBuilder([session], bool)
        one, two = [entry(0, 10, 10, 1), entry(1, 26, 10, 2)], [entry(2, 80, 10, 3)]
        builder.add_frame(0, 30, 4, [("a", one, 3), ("b", two, 3)])
        builder.add_frame(0, 35, 4, [("a", one, 3)])            # too close to the first: not kept
        picture = np.full((16, 16), 0xFFFFFFFF, dtype=np.uint32)
        places = []
        image = render_sheet(Sheet([Panel([Cell(picture, ref=builder.numbers["a"]),
                                           Cell(picture, ref=builder.numbers["b"])], 2, 16, 16, title="T",
                                          variable_cells=True)], legend=["legend"], scale=2), places)
        image.save(self.sprites / "sheet_sprites_grouped.png")
        builder.files["sheet_sprites_grouped.png"] = {"size": list(image.size), "cells": places}
        builder.save(self.sprites / fixes.INDEX_FILE, [])
        self.image, self.places = image, places
        for target in ("pysg.game_data.local_game_dir", "pysg.sprite_fixes.game_fixes"):
            patcher = patch(target, side_effect=self._local if "local" in target else self._fixes)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _local(self, setname, root=None):
        return self.root / "local" / setname

    def _fixes(self, setname, parent=None):
        return fixes.load_fixes(self._local(setname) / "sprite_fixes.json")

    def test_the_index_gives_the_place_of_each_sprite(self):
        index = fixes.SheetIndex.load(self.sprites)
        x, y, width, height, number = self.places[0]
        self.assertEqual(Image.open(self.sprites / "sheet_sprites_grouped.png").convert("RGBA").getpixel(
            (x + width // 2, y + height // 2)), (255, 255, 255, 255))
        self.assertEqual(index.cell_at("sheet_sprites_grouped.png", x + 3, y + 3)[4], number)
        self.assertIsNone(index.cell_at("sheet_sprites_grouped.png", 1, 1))
        self.assertEqual(index.seen[number], [0])
        self.assertEqual(index.frames[0]["objects"], [[0, 10, 10, 3], [1, 80, 10, 3]])
        self.assertEqual(index.pose(0), ((1, 0, 0, 0), (2, 16, 0, 0)))

    def test_a_sheet_that_cannot_be_corrected_says_why(self):
        self.image.save(self.sprites / "sheet_scenery_layer1.png")

        def notes():
            """Text of the menu that a left click opens on each sheet."""
            panel = SpritePanel()
            panel.load(self.sprites, "dino", self.root / "sessions")
            found = {}
            for path in sorted(self.sprites.glob("*.png")):
                panel.current_path = path
                with patch.object(panel, "_context_menu") as opened:       # a real menu would wait for a choice
                    panel._sprite_clicked(QPoint(1, 1))
                if opened.called:
                    action, = panel.fix_menu(1, 1).actions()
                    self.assertFalse(action.isEnabled())
                    found[path.name] = action.text()
            return found

        self.assertEqual(list(notes()), ["sheet_scenery_layer1.png"])
        (self.sprites / fixes.INDEX_FILE).unlink()
        (self.sprites / "neogeo_report.json").write_text("{}")
        old = notes()
        self.assertIn("fondali", old["sheet_scenery_layer1.png"])
        self.assertIn("Genera sprite sheet", old["sheet_sprites_grouped.png"])
        (self.sprites / "neogeo_report.json").unlink()
        self.assertIn("CPS-1", notes()["sheet_sprites_grouped.png"])

    def test_right_click_discard_undo(self):
        panel = SpritePanel()
        panel.load(self.sprites, "dino", self.root / "sessions")
        x, y, _, _, number = self.places[0]
        texts = lambda place: [action.text() for action in panel.fix_menu(place[0] + 5, place[1] + 5).actions()]
        self.assertEqual(texts(self.places[0]), ["Fusi insieme…", "Pezzo di troppo da togliere…", "Mancano parti…", "Scarta dagli sheet"])
        self.assertEqual(texts(self.places[1]), ["Mancano parti…", "Scarta dagli sheet"])      # one block only
        self.assertIsNone(panel.fix_menu(1, 1))
        self.assertTrue(panel.apply_button.isHidden())
        panel.correct(number, fixes.DISCARD)
        self.assertFalse(panel.apply_button.isHidden())
        self.assertEqual(len(self._fixes("dino")), 1)
        self.assertEqual(len(texts(self.places[0])), 2)
        reloaded = SpritePanel()
        reloaded.load(self.sprites, "dino", self.root / "sessions")
        self.assertEqual(len(reloaded.fixes), 1)
        panel.fix_menu(x + 5, y + 5).actions()[-1].trigger()
        self.assertEqual(self._fixes("dino"), [])
        self.assertTrue(panel.apply_button.isHidden())

    def test_a_click_highlights_the_sprite_and_opens_its_menu(self):
        panel = SpritePanel()
        panel.load(self.sprites, "dino", self.root / "sessions")
        x, y, width, height, _ = self.places[1]
        with patch.object(panel, "fix_menu") as opened:     # a real menu would wait for a choice
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, pos=QPoint(x + 5, y + 5))
            self.assertEqual(opened.call_count, 1)
            self.assertFalse(panel.image.frame.isHidden())
            self.assertEqual(panel.image.frame.geometry().getRect(), (x, y, width, height))
            panel.zoom.setCurrentIndex(panel.zoom.findData("200%"))
            self.assertEqual(panel.image.frame.geometry().getRect(), (2 * x, 2 * y, 2 * width, 2 * height))
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, pos=QPoint(1, 1))      # the legend
            self.assertEqual(opened.call_count, 1)
            self.assertTrue(panel.image.frame.isHidden())

    def test_a_click_without_a_sheet_does_nothing(self):
        panel = SpritePanel()
        QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        self.assertEqual(panel.selection, [])

    def test_several_sprites_discarded_and_restored_together(self):
        panel = SpritePanel()
        panel.load(self.sprites, "dino", self.root / "sessions")
        first, second = ((QPoint(place[0] + 5, place[1] + 5)) for place in self.places[:2])
        keys = Qt.KeyboardModifier
        with patch.object(panel, "fix_menu") as opened:
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ControlModifier, first)
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ControlModifier, second)
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ControlModifier, QPoint(1, 1))
            self.assertEqual(opened.call_count, 0)
            self.assertEqual(panel.selection, self.places[:2])
            self.assertEqual([box.getRect() for box in panel.image.others], [tuple(self.places[0][:4])])
            self.assertIn("2 sprite selezionati", panel.size_label.text())
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ControlModifier, second)
            self.assertEqual(panel.selection, self.places[:1])
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ShiftModifier, second)
            self.assertEqual(panel.selection, self.places[:2])
            panel.selected_cell = self.places[1]
            QTest.mouseClick(panel.image, Qt.MouseButton.LeftButton, keys.ShiftModifier, first)     # backwards
            self.assertEqual(panel.selection, [self.places[1], self.places[0]])
        actions = panel.fix_menu(first.x(), first.y()).actions()
        self.assertEqual([action.text() for action in actions], ["Scarta dagli sheet (2)"])
        actions[0].trigger()
        self.assertEqual([fix["type"] for fix in self._fixes("dino")], [fixes.DISCARD] * 2)
        self.assertEqual(panel.selection, [])
        panel.selection = [list(place) for place in self.places[:2]]
        actions = panel.fix_menu(first.x(), first.y()).actions()
        self.assertEqual([action.text() for action in actions], ["Rimuovi le correzioni (2)"])
        actions[0].trigger()
        self.assertEqual(self._fixes("dino"), [])

    def test_delete_discards_the_chosen_sprites_also_from_the_open_menu(self):
        panel = SpritePanel()
        panel.load(self.sprites, "dino", self.root / "sessions")
        panel.discard_selected()                                    # nothing chosen
        self.assertEqual(self._fixes("dino"), [])
        x, y = self.places[0][0] + 5, self.places[0][1] + 5
        panel.selected_cell = self.places[0]
        menu = panel.fix_menu(x, y)
        menu.popup(QPoint(0, 0))
        QTest.keyClick(menu, Qt.Key.Key_Delete)
        self.assertEqual(len(self._fixes("dino")), 1)
        self.assertEqual(panel.selection, [])
        panel.selection = [list(place) for place in self.places[:2]]
        panel.discard_selected()                                    # the first one already is: only the second
        self.assertEqual([fix["type"] for fix in self._fixes("dino")], [fixes.DISCARD] * 2)

    def test_after_a_discard_the_view_stays_on_the_same_sprites(self):
        """It went to the result of an older correction, chosen for no visible reason."""
        joined = fixes.join_fixes([(1, 0, 0, 0)], [[(2, 16, 0, 0)]])       # old: its result is the first cell
        fixes.save_fixes(self._local("dino") / "sprite_fixes.json", joined)
        panel = SpritePanel()
        panel.resize(500, 160)
        panel.load(self.sprites, "dino", self.root / "sessions")
        panel.zoom.setCurrentIndex(panel.zoom.findData("200%"))
        panel.correct(self.places[1][4], fixes.DISCARD)
        panel._apply_fixes()
        self.assertIsNone(panel._to_reveal)
        panel.show()
        QTest.qWait(1)
        bar = panel.scroll.verticalScrollBar()
        bar.setValue(10)
        made = fixes.SheetIndex.load(self.sprites)
        made.fixes = fixes.fixes_digest(self._fixes("dino"))
        cells = made.sheets["sheet_sprites_grouped.png"]["cells"]
        cells[:] = [[cell[0], cell[1] + 7, *cell[2:]] for cell in cells if cell[4] != self.places[1][4]]
        with patch.object(fixes.SheetIndex, "load", return_value=made):
            panel.load(self.sprites, "dino", self.root / "sessions")
        QTest.qWait(1)
        self.assertEqual(panel.selection, [])
        self.assertEqual(bar.value(), min(bar.maximum(), 10 + 2 * 7))
        self.assertGreater(bar.value(), 10)

    def test_after_applying_the_panel_goes_to_the_corrected_sprite(self):
        """The sheet follows the ROM order: the corrected sprite may be somewhere else."""
        x, y, width, height, number = self.places[0]
        joined = fixes.join_fixes([(1, 0, 0, 0)], [[(2, 16, 0, 0)]])       # makes the pose of the first cell
        fixes.save_fixes(self._local("dino") / "sprite_fixes.json", joined)
        panel = SpritePanel()
        requests = []
        panel.regenerate_requested.connect(lambda: requests.append(1))
        panel.load(self.sprites, "dino", self.root / "sessions")
        with patch.object(panel.index, "find", return_value=[("sheet", self.places[0])]):      # not applied yet
            panel.apply_button.click()
        self.assertEqual(requests, [1])
        self.assertIsNone(panel.selected_cell)
        builder_index = fixes.SheetIndex.load(self.sprites)
        with patch.object(fixes.SheetIndex, "load", return_value=builder_index):
            builder_index.fixes = fixes.fixes_digest(joined)                # as made again with the correction
            panel.load(self.sprites, "dino", self.root / "sessions")
        self.assertEqual(panel.selected_cell, [x, y, width, height, number])
        self.assertIn("cornice verde", panel.info.text())
        self.assertEqual(panel.pixmap.toImage().pixelColor(x + 1, y + height // 2).name(), "#35c46a")

    def test_sheets_follow_the_rom_so_a_shared_tile_does_not_move_a_sprite(self):
        from pysg.__main__ import rom_order

        nonempty = [True] * 100
        nonempty[0] = False
        sprites = {"hero big": (50, 51, 52, 53), "other": (70, 71), "hero small": (54, 0, 0, 0),
                   "hero with the shared shadow 5": (5, 48, 49), "nothing": (0,)}
        self.assertEqual(sorted(sprites, key=lambda name: rom_order(name, sprites[name], nonempty)),
                         ["nothing", "hero with the shared shadow 5", "hero big", "hero small", "other"])

    def test_missing_parts_shows_what_lies_beyond_the_edge_of_the_screen(self):
        from PySide6.QtCore import QRect

        from pysg.sprite_fix_view import JoinDialog

        session = SimpleNamespace(path=Path("dino_play"), manifest={"setname": "dino",
                                                                    "screen": {"width": 384, "height": 224}})
        builder = fixes.IndexBuilder([session], bool)
        builder.add_frame(0, 30, 4, [("cut", [entry(0, -42, 100, 1)], 3), ("part", [entry(1, -26, 100, 2)], 3),
                                     ("inside", [entry(2, 80, 10, 3)], 3)])
        places = [[0, 0, 16, 16, number] for number in builder.numbers.values()]
        builder.files["sheet.png"] = {"size": [16, 16], "cells": places}
        builder.save(self.sprites / fixes.INDEX_FILE, [])
        index = fixes.SheetIndex.load(self.sprites)
        art = MagicMock()
        art.draw.side_effect = lambda tiles, colors, palette, width, height, into=None: np.zeros((height, width),
                                                                                                 dtype=np.uint32)
        art.tiles = np.zeros((4, 16, 16), dtype=np.uint8)
        art.TRANSPARENT = 15
        art.TILE = 16
        art.tile = lambda code: art.tiles[code % 4]
        art_of = MagicMock(return_value=art)
        dialog = JoinDialog(index, art_of, builder.numbers["cut"])
        self.assertEqual(dialog.area.getRect(), (-58, 0, 384 + 58, 224))
        self.assertFalse(dialog.edge_note.isHidden())
        dialog.toggle_at(58 - 26 + 4, 104)              # the part, beyond the edge too
        self.assertEqual(dialog.fixes()[0]["dx"], 16)
        dialog.discard_button.click()
        self.assertEqual([fix["type"] for fix in dialog.fixes()], [fixes.DISCARD])
        inside = JoinDialog(index, art_of, builder.numbers["inside"])
        self.assertEqual(inside.area.getRect(), (0, 0, 384, 224))
        self.assertTrue(inside.edge_note.isHidden())
        for available in (QRect(0, 0, 1536, 816), QRect(0, 0, 1024, 560)):      # the buttons stay on the screen
            size = dialog.fitted_size(available)
            self.assertLessEqual(size.height(), available.height() - dialog.DECORATION)
            dialog.resize(size)
            self.assertEqual(dialog.size(), size)
            dialog.layout().setGeometry(dialog.rect())
            self.assertTrue(dialog.rect().contains(dialog.buttons.geometry()))

    def test_the_window_for_an_extra_piece(self):
        from pysg.sprite_fix_view import SplitDialog, fix_text

        index = fixes.SheetIndex.load(self.sprites)
        art = MagicMock()
        art.draw.side_effect = lambda tiles, colors, palette, width, height, into=None: np.zeros((height, width),
                                                                                                 dtype=np.uint32)
        art.tiles = np.zeros((4, 16, 16), dtype=np.uint8)
        art.TRANSPARENT = 15
        art.TILE = 16
        art.tile = lambda code: art.tiles[code % 4]
        dialog = SplitDialog(index, art, self.places[0][4], remove=True)
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.assign_at(20, 4)
        self.assertEqual(dialog.fixes()[0]["pieces"], [0, fixes.REMOVED])
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(fix_text(dialog.fixes()[0]), "Pezzo di troppo: tolto")
        dialog.assign_at(4, 4)                      # nothing left: that is a discard
        self.assertFalse(dialog.save_button.isEnabled())
        both = SplitDialog(index, art, self.places[0][4])
        both._choose(both.REMOVE_BUTTON)
        both.assign_at(4, 4)
        both._choose(1)
        both.divide(1)                              # the bar leaves the removed blocks alone
        self.assertEqual(both.owner, [fixes.REMOVED, 1])

    def test_the_windows_show_a_turned_game_upright(self):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QColor, QImage

        from pysg.sprite_fix_view import Canvas

        picture = QImage(48, 16, QImage.Format.Format_ARGB32)
        picture.fill(QColor("black"))
        picture.setPixelColor(40, 2, QColor("white"))
        canvas = Canvas(2, rotation=270)
        canvas.show_picture(picture, [(QRect(32, 0, 16, 16), QColor("red"), 1)])
        self.assertEqual((canvas.width(), canvas.height()), (32, 96))
        self.assertEqual(canvas.picture.pixelColor(2, 7), QColor("white"))
        self.assertEqual(canvas.outlines[0][0].getRect(), (0, 0, 16, 16))       # the right end is now the top
        points = []
        canvas.pressed.connect(lambda x, y: points.append((x, y)))
        event = MagicMock()
        event.position.return_value.x.return_value, event.position.return_value.y.return_value = 4.0, 14.0
        canvas.mousePressEvent(event)
        self.assertEqual(points, [(40, 2)])

    def test_results_of_the_corrections(self):
        pose = ((1, 0, 0, 0), (2, 40, 0, 0))
        self.assertEqual(fixes.fix_results(fixes.split_fix(pose, [0, 1])),
                         {min(one, fixes.mirrored(one)) for one in (((1, 0, 0, 0),), ((2, 0, 0, 0),))})
        self.assertEqual(fixes.fix_results(fixes.discard_fix(pose)), set())

    def test_sheets_without_index_say_so(self):
        (self.sprites / fixes.INDEX_FILE).unlink()
        panel = SpritePanel()
        panel.load(self.sprites, "dino", self.root / "sessions")
        actions = panel.fix_menu(5, 5).actions()
        self.assertEqual([action.isEnabled() for action in actions], [False])


if __name__ == "__main__":
    unittest.main()
