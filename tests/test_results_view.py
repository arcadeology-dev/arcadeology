import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem

from pysg.audio import write_wav
from pysg.results_view import (
    AnimationPanel,
    AudioPanel,
    animation_entries,
    export_animation,
    load_animation_frames,
    SpritePanel,
    audio_entries,
    format_time,
    renamed_track,
    sheet_entries,
    track_title,
)


def _make_output(root: Path, game: str) -> Path:
    audio = root / game / "audio"
    audio.mkdir(parents=True)
    tone = (3000 * np.sin(np.arange(8000) / 5)).astype(np.float32)
    write_wav(audio / "music_001_Theme.wav", np.stack([tone, tone], axis=1), 8000)
    write_wav(audio / "music_002_Jingle.wav", np.stack([tone, tone], axis=1), 8000)
    (audio / "audio_report.json").write_text(json.dumps({"tracks": {
        "music_001_Theme.wav": {"type": "loop", "loop_s": 42.3, "duration_s": 96.35},
        "music_002_Jingle.wav": {"type": "ends", "duration_s": 4.5},
    }}), encoding="utf-8")
    sprites = root / game / "sprites"
    for relative in ("level1/sheet_sprites.png", "level1/sheet_scroll3.png", "level2/sheet_sprites.png",
                     "work/batch/sheet_sprites_rom_000.png"):
        path = sprites / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (40, 30), (255, 0, 0, 255)).save(path)
    (sprites / "cps2_report.json").write_text("{}", encoding="utf-8")
    return root


def _make_animations(root: Path, game: str, session: str = "mslug_moveset_test") -> Path:
    from pysg.animations import save_apng

    folder = root / game / "animations" / session
    red = np.full((4, 2), 0xFFFF0000, np.uint32)
    blue = np.full((2, 4), 0xFF0000FF, np.uint32)
    save_apng(folder / "moves" / "001_right.png", [red, blue], (6, 12), [(-1, -4), (-2, -2)], fps=60)
    save_apng(folder / "cycles" / "001.png", [blue, red], (3, 3), [(-2, -2), (-1, -4)], fps=60)
    (folder / "animations_report.json").write_text(json.dumps({
        "setname": game, "session": session, "fps": 60.0,
        "moves": [{"file": "moves/001_right.png", "move": "right", "poses": 2, "durations": [6, 12], "count": 2},
                  {"file": "moves/002_missing.png", "move": "left", "poses": 2, "durations": [6, 6], "count": 1}],
        "cycles": [{"file": "cycles/001.png", "move": None, "poses": 2, "durations": [3, 3], "count": 5}],
        "part_cycles": [], "one_shots": []}), encoding="utf-8")
    return root / game / "animations"


class ResultsViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_audio_entries_use_the_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = _make_output(Path(temp_dir), "19xx")

            entries = audio_entries(root / "19xx" / "audio")

            self.assertEqual([entry["name"] for entry in entries], ["music_001_Theme", "music_002_Jingle"])
            self.assertEqual(entries[0]["type"], "giro")
            self.assertEqual(entries[1]["type"], "finisce")
            self.assertEqual(format_time(96350), "1:36")
            self.assertEqual(audio_entries(root / "missing"), [])

    def test_sheet_entries_skip_the_work_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sprites = _make_output(Path(temp_dir), "19xx") / "19xx" / "sprites"

            names = [str(path.relative_to(sprites)).replace("\\", "/") for path in sheet_entries(sprites)]

            self.assertEqual(names, ["level1/sheet_sprites.png", "level1/sheet_scroll3.png", "level2/sheet_sprites.png"])

    def test_panels_list_and_show_results(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = _make_output(Path(temp_dir), "19xx")
            audio, sprites = AudioPanel(), SpritePanel()
            try:
                audio.load(root / "19xx" / "audio")
                sprites.load(root / "19xx" / "sprites")

                self.assertEqual(audio.tracks.count(), 2)
                self.assertIn("giro", audio.tracks.item(0).text())
                self.assertIn("1:36", audio.tracks.item(0).text())
                self.assertTrue(audio.play_button.isEnabled())
                self.assertEqual(sprites.sheets.topLevelItemCount(), 2)   # level1, level2 folders
                self.assertIsNotNone(sprites.pixmap)
                self.assertEqual((sprites.pixmap.width(), sprites.pixmap.height()), (40, 30))
                self.assertEqual(sprites.zoom.currentText(), "100%")          # default zoom
                self.assertEqual(sprites.image.pixmap().width(), 40)
                self.assertTrue(audio.status.text().startswith("Uscita"))    # output device shown
                self.assertIsNone(audio.current_path)                          # loading does not start playback
                second = audio.tracks.item(1)
                audio.tracks.setCurrentItem(second)
                audio.tracks.itemClicked.emit(second)                          # one click plays the track
                self.assertEqual(audio.current_path.name, "music_002_Jingle.wav")
                audio.player.stop()
                from PySide6.QtMultimedia import QMediaDevices

                self.assertEqual(audio.device.count(), len(QMediaDevices.audioOutputs()))
                sprites.zoom.setCurrentText("200%")
                self.assertEqual(sprites.image.pixmap().width(), 80)

                audio.load(None)
                sprites.load(root / "other" / "sprites")
                self.assertEqual(audio.tracks.count(), 0)
                self.assertIn("Nessun audio", audio.info.text())
                self.assertIn("Nessuno sheet", sprites.info.text())
            finally:
                audio.player.stop()
                audio.close()
                sprites.close()

    def test_track_names_keep_type_and_code(self):
        self.assertEqual(track_title("music_033_Main_Theme"), "Main Theme")
        self.assertEqual(track_title("sfx_2_medium_160"), "")
        self.assertEqual(track_title("sfx_3_long_tonal_074_x24"), "")
        self.assertEqual(renamed_track("sfx_2_medium_160", "Heavy Machine Gun!"), "sfx_160_Heavy_Machine_Gun.wav")
        self.assertEqual(renamed_track("sfx_1_short_213_x2", "Sparo"), "sfx_213_Sparo.wav")
        self.assertEqual(renamed_track("music_033_Main_Theme", "Missione 1 – città"), "music_033_Missione_1_citta.wav")
        self.assertEqual(renamed_track("sfx_224_Voice_Metal_Slug", "Voce"), "sfx_224_Voce.wav")
        with self.assertRaises(ValueError):
            renamed_track("sfx_2_medium_160", " ?! ")

    def test_rename_updates_wav_report_and_track_list(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = _make_output(Path(temp_dir), "19xx")
            audio_dir = root / "19xx" / "audio"
            tracks_file = Path(temp_dir) / "19xx_tracks.txt"
            tracks_file.write_text("1|music_001_Theme.wav|330\n2|music_002_Jingle.wav|30\n", encoding="ascii")
            panel = AudioPanel()
            try:
                panel.load(audio_dir, tracks_file)
                panel.tracks.setCurrentRow(1)
                new_path = panel.rename_selected("Fanfara finale")

                self.assertEqual(new_path.name, "music_002_Fanfara_finale.wav")
                self.assertTrue(new_path.is_file())
                self.assertFalse((audio_dir / "music_002_Jingle.wav").exists())
                report = json.loads((audio_dir / "audio_report.json").read_text(encoding="utf-8"))["tracks"]
                self.assertEqual(report["music_002_Fanfara_finale.wav"]["type"], "ends")
                self.assertEqual(tracks_file.read_text(encoding="ascii").splitlines(),
                                 ["1|music_001_Theme.wav|330", "2|music_002_Fanfara_finale.wav|30"])
                self.assertEqual(panel.tracks.currentItem().data(Qt.ItemDataRole.UserRole), str(new_path))
                (audio_dir / "music_001_Taken.wav").write_bytes(b"")
                panel.load(audio_dir, tracks_file)
                panel.tracks.setCurrentRow(0)                                   # music_001_Taken
                panel.tracks.setCurrentRow(1)                                   # music_001_Theme
                with patch("PySide6.QtWidgets.QMessageBox.warning") as warning:  # name already taken
                    self.assertIsNone(panel.rename_selected("Taken"))
                    warning.assert_called_once()
                self.assertTrue((audio_dir / "music_001_Theme.wav").is_file())
            finally:
                panel.player.stop()
                panel.close()

    def test_hide_grid_joins_equal_cells_and_keeps_the_header(self):
        from pysg.layout import GRID, Cell, Panel, Sheet, render_sheet
        from pysg.results_view import hide_grid

        red = np.full((8, 6), 0xFFFF0000, np.uint32)
        blue = np.full((8, 6), 0xFF0000FF, np.uint32)
        sheet = Sheet([Panel([Cell(red), Cell(blue), Cell(red), Cell(blue)], 2, 6, 8, title="layer",
                             variable_cells=True)], legend=["legend text"], scale=1)
        rgba = np.asarray(render_sheet(sheet))
        clean = hide_grid(rgba)
        grid_rgb = np.array(GRID[:3], np.uint8)
        top = int(np.argmax((rgba[..., :3] == grid_rgb).all(axis=-1).any(axis=1)))
        np.testing.assert_array_equal(clean[:top, :rgba.shape[1]], rgba[:top])     # legend / title untouched
        body = clean[top:]
        self.assertFalse((body[..., :3] == grid_rgb).all(axis=-1).any())          # no grid left
        rows = [row for row in body if (row[:, 3] == 255).any() and (row[:, 0] == 255).any()]
        first = rows[0]
        opaque = first[first[:, 3] == 255]
        # the cell frames covered the outer pixel of each cell: the 4 inner red columns now touch the 4 blue ones
        colours = [tuple(int(v) for v in pixel[:3]) for pixel in opaque
                   if tuple(int(v) for v in pixel[:3]) in ((255, 0, 0), (0, 0, 255))]
        self.assertEqual(colours, [(255, 0, 0)] * 4 + [(0, 0, 255)] * 4)
        start = next(i for i, pixel in enumerate(first) if tuple(int(v) for v in pixel[:3]) == (255, 0, 0))
        self.assertTrue((first[start:start + 8, 3] == 255).all())        # contiguous: no transparent gap

    def test_sprite_viewer_scroll_resets_on_another_sheet_and_follows_zoom(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as temp_dir:
            sprites_dir = Path(temp_dir) / "sprites"
            sprites_dir.mkdir()
            for name in ("sheet_sprites_a.png", "sheet_sprites_b.png"):
                Image.new("RGBA", (1600, 4000), (255, 0, 0, 255)).save(sprites_dir / name)
            panel = SpritePanel()
            panel.resize(800, 500)
            panel.show()
            try:
                panel.load(sprites_dir)
                self.qt_app.processEvents()
                bars = panel.scroll.horizontalScrollBar(), panel.scroll.verticalScrollBar()
                bars[0].setValue(500)
                bars[1].setValue(2000)
                centre_y = (2000 + panel.scroll.viewport().height() / 2) / 4000
                panel.zoom.setCurrentText("200%")              # same sheet: same zone, twice as far
                self.assertAlmostEqual((bars[1].value() + panel.scroll.viewport().height() / 2) / 8000,
                                       centre_y, delta=0.01)
                items = [panel.sheets.topLevelItem(0)] if panel.sheets.topLevelItemCount() else []
                leaves = []
                while items:
                    item = items.pop(0)
                    if item.data(0, Qt.ItemDataRole.UserRole):
                        leaves.append(item)
                    items.extend(item.child(i) for i in range(item.childCount()))
                    if not item.parent():
                        index = panel.sheets.indexOfTopLevelItem(item)
                        if index + 1 < panel.sheets.topLevelItemCount():
                            items.append(panel.sheets.topLevelItem(index + 1))
                other = next(leaf for leaf in leaves if leaf is not panel.sheets.currentItem())
                panel.sheets.setCurrentItem(other)              # another sheet: back to the top-left corner
                self.qt_app.processEvents()
                self.assertEqual((bars[0].value(), bars[1].value()), (0, 0))
            finally:
                panel.close()

    def test_animation_entries_and_frames(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            animations = _make_animations(Path(temp_dir), "mslug")
            sessions = animation_entries(animations)
            self.assertEqual(len(sessions), 1)
            self.assertEqual(list(sessions[0]["kinds"]), ["moves", "cycles"])
            self.assertEqual(len(sessions[0]["kinds"]["moves"]), 1)               # missing file left out
            frames = load_animation_frames(sessions[0]["kinds"]["moves"][0]["path"])
            self.assertEqual(len(frames), 2)
            self.assertEqual(frames[0].shape, (4, 4, 4))
            self.assertEqual(animation_entries(Path(temp_dir) / "none"), [])

    def test_animation_panel_plays_with_the_game_timing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            animations = _make_animations(Path(temp_dir), "mslug")
            panel = AnimationPanel()
            try:
                panel.load(animations)
                self.assertEqual(len(panel.frames), 2)                              # first move selected
                self.assertTrue(panel.timer.isActive())
                self.assertEqual(panel.timer.interval(), 100)                       # 6 frames at 60 fps
                self.assertEqual(panel.image.pixmap().width(), 8)                   # 200% by default
                self.assertIn("Posa 1/2", panel.pose_label.text())
                width = panel.minimumSizeHint().width()
                panel.step(1)                                                       # by hand: pauses
                # the pose text changes width: it must not move the splitters of the window
                self.assertEqual(panel.minimumSizeHint().width(), width)
                self.assertFalse(panel.playing)
                self.assertFalse(panel.timer.isActive())
                self.assertIn("Posa 2/2 · 12 frame (200 ms)", panel.pose_label.text())
                panel.speed.setCurrentText("50%")
                panel.toggle_play()
                self.assertEqual(panel.timer.interval(), 400)
                panel.load(None)
                self.assertIn("Nessuna animazione", panel.info.text())
            finally:
                panel.close()

    def test_export_formats_keep_pixels_and_timing(self):
        red = np.zeros((4, 3, 4), np.uint8); red[1:3, 1] = (255, 0, 0, 255)
        blue = np.zeros((4, 3, 4), np.uint8); blue[0, :] = (0, 0, 255, 255)
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            gif = export_animation([red, blue], [100, 200], folder / "a.gif", "gif", scale=2)
            with Image.open(gif) as image:
                self.assertEqual((image.n_frames, image.size), (2, (6, 8)))
                image.seek(1)
                pixels = np.asarray(image.convert("RGBA"))
                self.assertEqual(tuple(pixels[0, 0]), (0, 0, 255, 255))
                self.assertEqual(pixels[7, 5, 3], 0)                           # transparent
                self.assertEqual(image.info.get("duration"), 200)
            apng = export_animation([red, blue], [100, 200], folder / "a.png", "apng")
            with Image.open(apng) as image:
                self.assertEqual(image.n_frames, 2)
                self.assertTrue((np.asarray(image.convert("RGBA")) == red).all())
            strip = export_animation([red, blue], [100, 200], folder / "s.png", "strip")
            with Image.open(strip) as image:
                self.assertEqual(image.size, (6, 4))
            pose = export_animation([red, blue], [100, 200], folder / "p.png", "pose", scale=3, pose=1)
            with Image.open(pose) as image:
                self.assertEqual(image.size, (9, 12))

    def test_animation_panel_saves_what_is_shown(self):
        from unittest.mock import patch as mock_patch

        with tempfile.TemporaryDirectory() as temp_dir:
            animations = _make_animations(Path(temp_dir), "mslug")
            panel = AnimationPanel()
            try:
                panel.load(animations)
                target = Path(temp_dir) / "export" / "walk"
                with mock_patch("PySide6.QtWidgets.QFileDialog.getSaveFileName",
                                return_value=(str(target), "GIF animata (*.gif)")) as dialog:
                    saved = panel.save_as()
                self.assertEqual(saved, target.with_suffix(".gif"))
                self.assertTrue(dialog.call_args.args[2].endswith("mslug_001_right.gif"))   # default name
                with Image.open(saved) as image:
                    self.assertEqual((image.n_frames, image.size), (2, (8, 8)))         # zoom 200%
                with mock_patch("subprocess.Popen") as popen:
                    panel.open_folder()
                if os.name == "nt":
                    self.assertEqual(popen.call_args.args[0][:2], ["explorer", "/select,"])
            finally:
                panel.close()

    def test_main_window_loads_result_tabs_when_shown(self):
        from pysg.app import MainWindow

        with tempfile.TemporaryDirectory() as temp_dir:
            root = _make_output(Path(temp_dir) / "output", "19xx")
            with patch.object(MainWindow, "scan_roms"), patch.object(MainWindow, "_save_settings"):
                window = MainWindow()
                try:
                    window.output_path.setText(str(root))
                    item = QListWidgetItem("19xx")
                    item.setData(Qt.ItemDataRole.UserRole, "19xx")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)
                    self.assertEqual(window.audio_panel.tracks.count(), 0)   # not shown yet: not loaded

                    window.result_tabs.setCurrentWidget(window.audio_panel)
                    self.assertEqual(window.audio_panel.tracks.count(), 2)
                    window.result_tabs.setCurrentWidget(window.sprite_panel)
                    self.assertEqual(window.sprite_panel.sheets.topLevelItemCount(), 2)
                    _make_animations(root, "19xx")
                    window.activity_bar.buttons["animations"].click()
                    self.assertIs(window.result_tabs.currentWidget(), window.animation_panel)
                    self.assertEqual(window.animation_panel.tree.topLevelItemCount(), 1)
                finally:
                    window.audio_panel.player.stop()
                    window.close()


if __name__ == "__main__":
    unittest.main()
