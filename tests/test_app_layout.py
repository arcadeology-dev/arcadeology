import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from pysg import app


class TourHelperTests(unittest.TestCase):
    def test_tour_environment_comes_from_the_profile(self):
        profile = {"setname": "gigawing", "auto_tour": {"level_addr": "0xFF7341", "last_level": 7, "static_seconds": 20}}
        env = app.tour_environment(profile, 2, base={"PATH": "x"})
        self.assertEqual(env["SG_TOUR_LEVEL_ADDR"], "0xFF7341")
        self.assertEqual(env["SG_TOUR_LAST"], "7")
        self.assertEqual(env["SG_TOUR_STATIC_SECONDS"], "20")
        self.assertEqual(env["SG_PLANE"], "2")
        self.assertEqual(env["SG_LEVEL"], "0")
        self.assertEqual(env["PATH"], "x")
        self.assertNotIn("SG_TOUR_END_SECONDS", env)
        self.assertEqual(app.tour_environment(profile, None, base={})["SG_PLANE"], "")

    def test_levels_of_a_recorded_game_come_from_the_level_read(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            session = Path(temp_dir)
            (session / "manifest.json").write_text(json.dumps({"frame_reads": [
                {"tag": "level", "cpu": ":maincpu", "start": 1, "size": 1, "file": "read_level.bin"}]}),
                encoding="utf-8")
            # boot garbage (183), attract on level 1 for 6 s, level 3 for 10 min, level 4 for 4 s
            data = bytes([183]) * 209 + bytes([0]) * 363 + bytes([2]) * 38000 + bytes([3]) * 280
            (session / "read_level.bin").write_bytes(data)
            self.assertEqual(app.read_levels(session, 7), [3])
            self.assertEqual(app.read_levels(session, 7, min_frames=100), [1, 3, 4])
            self.assertEqual(app.read_levels(session, None, min_frames=100), [1, 3, 4, 184])
        self.assertEqual(app.profile_max_level(app.load_profiles()["gigawing"]), 8)
        self.assertEqual(app.read_levels(Path("missing-session"), 7), [])

    def test_published_sheet_sessions_come_from_the_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            self.assertEqual(app.published_sheet_sessions("neogeo", output), [])
            (output / "neogeo_report.json").write_text(json.dumps(
                {"sessions": [{"session": "mslug_tour_old"}, {"session": "mslug_play_old"}]}), encoding="utf-8")
            self.assertEqual(app.published_sheet_sessions("neogeo", output), ["mslug_tour_old", "mslug_play_old"])
            self.assertEqual(app.published_sheet_sessions("cps2", output), [])

    def test_sessions_ticked_when_a_game_is_opened(self):
        names = ["g_tour_a_stretch_1-9", "g_tour_b", "g_tour_a", "g_capture_c"]
        pick = app.default_sheet_sessions
        self.assertEqual(pick(names, []), ["g_tour_b"])                                  # newest whole session
        self.assertEqual(pick(names, ["g_tour_a", "g_capture_c"]), ["g_tour_a", "g_capture_c"])
        self.assertEqual(pick(names, ["g_tour_a_stretch_1-9"]), ["g_tour_b"])
        self.assertEqual(pick(names, ["deleted"]), ["g_tour_b"])
        self.assertEqual(pick(names[:1], []), names[:1])
        self.assertEqual(pick([], []), [])

    def test_tour_environment_requires_a_level_address(self):
        with self.assertRaises(ValueError):
            app.tour_environment({"setname": "x"}, None, base={})

    def test_tour_environment_passes_board_specific_settings(self):
        profile = app.load_profiles()["mslug"]
        env = app.tour_environment(profile, profile["auto_tour"]["default_choice"], base={})
        self.assertEqual(env["SG_TOUR_LEVEL_ADDR"], "0x10E3B7")
        self.assertEqual(env["SG_TOUR_LAST"], "6")
        self.assertEqual(env["SG_TOUR_FIRE"], ":edge:joy:JOY1|P1 A")
        self.assertEqual(env["SG_TOUR_PROGRESS_ADDR"], "0x106E98")
        self.assertEqual(env["SG_PLANE"], "4")              # heavy machine gun
        with self.assertRaises(ValueError):
            app.tour_environment({"auto_tour": {"level_addr": "1", "env": {"PATH": "x"}}}, None, base={})
        self.assertEqual(env["SG_PLAYERS"], "1")

    def test_tour_for_two_players_from_the_family_template(self):
        profile = app.load_profiles()["mslug"]
        self.assertTrue(app.tour_two_players(profile))
        env = app.tour_environment(profile, 4, base={}, players=2)
        self.assertEqual(env["SG_PLAYERS"], "1,2")
        self.assertEqual(env["SG_TOUR_START"], ":edge:joy:START|2 Players Start")
        self.assertEqual(env["SG_TOUR_COIN"], ":AUDIO_COIN|Coin 2")
        self.assertEqual(env["SG_TOUR_MIRROR"], ":edge:joy:JOY1|P1 =>:edge:joy:JOY2|P2 ")
        self.assertEqual(env["SG_TOUR_PROGRESS_ADDR"], "0x106E98")                  # the game's own env kept
        gigawing = app.load_profiles()["gigawing"]
        self.assertFalse(app.tour_two_players(gigawing))
        with self.assertRaises(ValueError):
            app.tour_environment(gigawing, 1, base={}, players=2)

    def test_supported_cps2_profiles_have_a_tour(self):
        profiles = app.load_profiles()
        self.assertEqual(profiles["19xx"]["auto_tour"]["level_addr"], "0xFF4DD4")
        self.assertEqual(profiles["gigawing"]["auto_tour"]["level_addr"], "0xFF7341")

    def test_tour_levels_and_session_kind(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            session = Path(temp_dir)
            self.assertEqual(app.tour_levels(session), [])
            (session / "tour_log.txt").write_text(
                "gigawing tour: level byte 0xFF7341\n"
                "level value 7 (level 8) from frame 1736\n"
                "level value 0 (level 1) from frame 3745\n"
                "level value 1 (level 2) from frame 16260\n"
                "level value 0 (level 1) from frame 20000\n",
                encoding="utf-8",
            )
            self.assertEqual(app.tour_levels(session), [8, 1, 2])
        self.assertEqual(app.session_kind("gigawing_tour_ruby"), "Giro automatico")
        self.assertEqual(app.session_kind("19xx_play_20261130_101010_1"), "Partita")
        self.assertEqual(app.session_kind("19xx_capture_20261130_101010"), "Demo")
        self.assertEqual(app.session_kind("bankprobe"), "Altro")
        self.assertEqual(app.format_size(3 << 29), "1.50 GB")
        self.assertEqual(app.format_size(5 << 20), "5 MB")


class MainWindowLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.mame = self.root / "mame"
        self.roms = self.root / "roms"
        for path in (self.project / "sessions", self.mame, self.roms):
            path.mkdir(parents=True)
        (self.mame / "mame.exe").touch()
        for name in ("gigawing", "19xx", "pacman"):
            (self.roms / f"{name}.zip").touch()
        patches = [
            patch("pysg.app.ROOT", self.project),
            patch("pysg.app.PROFILE_DRAFTS_FILE", self.root / "drafts.json"),
            patch.object(app.MainWindow, "_save_settings"),
            patch.object(app.MainWindow, "_load_settings", lambda window: self._settings(window)),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(self.temp.cleanup)

    def _settings(self, window):
        window.mame_path.setText(str(self.mame))
        window.rom_path.setText(str(self.roms))
        window.output_path.setText(str(self.root / "output"))
        window.m1_path.setText(str(self.root / "m1"))

    def _session(self, name, frames, setname="gigawing", tour_log=None):
        path = self.project / "sessions" / name
        path.mkdir()
        (path / "manifest.json").write_text(json.dumps({"setname": setname, "frames": frames}), encoding="utf-8")
        if tour_log:
            (path / "tour_log.txt").write_text(tour_log, encoding="utf-8")
        return path

    def _window(self):
        window = app.MainWindow()
        self.addCleanup(lambda: (window.close(), self.qt_app.processEvents()))
        return window

    def _select(self, window, setname):
        for index in range(window.games.count()):
            if window.games.item(index).data(Qt.ItemDataRole.UserRole) == setname:
                window.games.setCurrentRow(index)
                return
        self.fail(f"{setname} not listed")

    def test_game_list_has_status_and_filters(self):
        window = self._window()
        self.assertFalse(window.settings_banner.isVisibleTo(window))
        statuses = {
            window.games.item(i).data(Qt.ItemDataRole.UserRole): window.games.item(i).data(app.GAME_STATUS_ROLE)
            for i in range(window.games.count())
        }
        self.assertEqual(statuses, {"19xx": "supported", "gigawing": "supported", "pacman": "unsupported"})
        window.only_supported.setChecked(True)
        visible = [window.games.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(window.games.count()) if not window.games.item(i).isHidden()]
        self.assertEqual(visible, ["19xx", "gigawing"])
        window.game_search.setText("giga")
        visible = [window.games.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(window.games.count()) if not window.games.item(i).isHidden()]
        self.assertEqual(visible, ["gigawing"])
        self.assertEqual(window.selected_game, "gigawing")   # hidden selection moves to a visible game

    def test_game_list_filters_by_system(self):
        window = self._window()
        systems = {window.games.item(i).data(Qt.ItemDataRole.UserRole): window.games.item(i).data(app.GAME_SYSTEM_ROLE)
                   for i in range(window.games.count())}
        self.assertEqual(systems, {"19xx": "cps2", "gigawing": "cps2", "pacman": app.OTHER_SYSTEM})
        labels = [window.game_system.itemText(i) for i in range(window.game_system.count())]
        self.assertEqual(labels[0], "Tutti i sistemi (3)")
        self.assertIn("CPS-2 (2)", labels)
        self.assertEqual(labels[-1], "Altri sistemi (1)")

        def visible():
            return [window.games.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(window.games.count()) if not window.games.item(i).isHidden()]

        window.game_system.setCurrentIndex(window.game_system.findData("cps2"))
        self.assertEqual(visible(), ["19xx", "gigawing"])
        self.assertEqual(window.settings.value("game_system"), "cps2")
        window.game_search.setText("19")
        self.assertEqual(visible(), ["19xx"])                          # combined with the search
        window.game_search.setText("")
        window.game_system.setCurrentIndex(window.game_system.findData(app.OTHER_SYSTEM))
        self.assertEqual(visible(), ["pacman"])
        window.scan_roms()                                             # a new scan keeps the choice
        self.assertEqual(window.game_system.currentData(), app.OTHER_SYSTEM)
        self.assertEqual(visible(), ["pacman"])
        window.game_system.setCurrentIndex(0)
        self.assertEqual(visible(), ["19xx", "gigawing", "pacman"])

    def test_maps_button_runs_on_whole_sessions_of_scroll_layer_games(self):
        window = self._window()
        self._session("gigawing_play_1", 600)
        self._session("gigawing_play_1_stretch_1-60", 60)
        self._select(window, "gigawing")
        window._populate_sessions()
        for item in window._session_items():
            item.setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(window.maps_button.isVisibleTo(window))
        self.assertTrue(window.maps_button.isEnabled())
        with patch.object(window, "_start_job") as start, patch.object(window, "_confirm_power", return_value=True), \
                patch.object(window, "_run_pysg") as run:
            window.maps_button.click()
            start.call_args.args[1](print, None, None)
        self.assertEqual(start.call_args.kwargs["result_view"], "maps")
        arguments = run.call_args.args[0]
        self.assertEqual([arguments[0], Path(arguments[1]).name, arguments[2]],
                         ["maps", "gigawing_play_1", "--output-root"])
        self.assertIn("8=tutorial", arguments)
        self._select(window, "pacman")
        self.assertFalse(window.maps_button.isVisibleTo(window))

    def test_fonts_button_runs_pysg_fonts_and_shows_the_sprite_tab(self):
        window = self._window()
        self._session("gigawing_play_1", 600)
        self._select(window, "gigawing")
        window._populate_sessions()
        for item in window._session_items():
            item.setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(window.fonts_button.isVisibleTo(window))
        self.assertTrue(window.fonts_button.isEnabled())
        with patch.object(window, "_start_job") as start, patch.object(window, "_confirm_power", return_value=True), \
                patch.object(window, "_run_pysg") as run:
            window.fonts_button.click()
            start.call_args.args[1](print, None, None)
        self.assertEqual(start.call_args.kwargs["result_view"], "sprites")
        arguments = run.call_args.args[0]
        self.assertEqual([arguments[0], Path(arguments[1]).name, arguments[2]],
                         ["fonts", "gigawing_play_1", "--output-root"])
        self._select(window, "pacman")
        self.assertFalse(window.fonts_button.isVisibleTo(window))

    def test_activity_bar_switches_views_and_hides_the_panels(self):
        window = self._window()
        bar = window.activity_bar
        self.assertEqual(list(bar.buttons), ["games", "sessions", "sprites", "audio", "animations", "maps", "log",
                                             "settings"])
        self.assertIs(window.settings_button, bar.buttons["settings"])
        self.assertEqual([window.result_tabs.tabText(i) for i in range(window.result_tabs.count())],
                         ["Sessioni", "Sprite", "Audio", "Animazioni", "Mappe"])               # the log is in the bottom panel
        bar.buttons["sprites"].click()
        self.assertIs(window.result_tabs.currentWidget(), window.sprite_panel)
        window.result_tabs.setCurrentWidget(window.audio_panel)       # tabs and bar stay in step both ways
        self.assertEqual(bar.checked_view(), "audio")
        self.assertTrue(bar.buttons["games"].isChecked())
        bar.buttons["games"].click()
        self.assertTrue(window.side_panel.isHidden())
        self.assertFalse(bar.buttons["games"].isChecked())
        window.toggle_side_panel()                                     # Ctrl+B
        self.assertFalse(window.side_panel.isHidden())
        self.assertTrue(window.bottom_panel.isHidden())                # the log panel starts closed
        bar.buttons["log"].click()
        self.assertFalse(window.bottom_panel.isHidden())
        self.assertEqual(bar.checked_view(), "audio")                  # the log is not a view
        window.close_log_button.click()
        self.assertTrue(window.bottom_panel.isHidden())
        self.assertFalse(bar.buttons["log"].isChecked())
        self.assertFalse(window.log_status_button.isChecked())
        window.log_status_button.click()                               # the Log button of the status bar
        self.assertFalse(window.bottom_panel.isHidden())
        self.assertTrue(bar.buttons["log"].isChecked())
        window.log_status_button.click()
        self.assertTrue(window.bottom_panel.isHidden())
        window.toggle_bottom_panel()                                   # Ctrl+J
        self.assertTrue(window.log_status_button.isChecked())
        window.set_side_panel_visible(False)
        reopened = self._window()                                      # panels and view are remembered
        self.assertTrue(reopened.side_panel.isHidden())
        self.assertFalse(reopened.bottom_panel.isHidden())
        self.assertIs(reopened.result_tabs.currentWidget(), reopened.audio_panel)
        reopened.set_side_panel_visible(True)
        reopened.set_bottom_panel_visible(False)
        reopened.result_tabs.setCurrentIndex(0)

    def test_completed_task_shows_its_result_tab(self):
        window = self._window()
        window.result_tabs.setCurrentIndex(0)
        window._job_title = "sheets"
        window._job_result_view = "sprites"
        window._job_completed(None)
        self.assertIs(window.result_tabs.currentWidget(), window.sprite_panel)
        self.assertEqual(window.activity_bar.checked_view(), "sprites")
        window._job_result_view = None                                  # other tasks leave the tab alone
        window.result_tabs.setCurrentIndex(0)
        window._job_completed(None)
        self.assertEqual(window.result_tabs.currentIndex(), 0)

    def test_only_failures_make_the_taskbar_button_ask_for_attention(self):
        window = self._window()
        for seconds, failed, enabled, notified, alerts in (
                (10, False, True, False, 0), (60, False, True, True, 0), (10, True, True, False, 1),
                (60, True, True, True, 1), (10, False, False, False, 1), (60, False, True, False, 1)):
            window.settings.setValue("notifications", enabled)
            window._job_started = app.time.monotonic() - seconds
            with patch.object(window.notices, "job_ended", return_value=notified), \
                    patch.object(QApplication, "alert") as alert:
                window._notify_job_end("Done", "Sheets", failed)
            self.assertEqual(alert.call_count, alerts, (seconds, failed, enabled, notified))
        window.settings.remove("notifications")

    def test_failed_task_opens_the_log_panel(self):
        window = self._window()
        window.set_bottom_panel_visible(False)
        with patch.object(app.QMessageBox, "critical") as critical:
            window._job_failed("boom")
        critical.assert_called_once()
        self.assertFalse(window.bottom_panel.isHidden())
        self.assertIn("boom", window.log.toPlainText())
        window.set_bottom_panel_visible(False)

    def test_game_card_title_and_chips(self):
        window = self._window()
        self._select(window, "gigawing")
        chips = [window.game_chips.itemAt(i).widget() for i in range(window.game_chips.count())]
        chips = [(label.text(), label.property("chip")) for label in chips if label is not None]
        self.assertEqual(window.game_title.text(), "Giga Wing (USA 990222)")
        self.assertEqual(chips, [("CPS-2", "family"), ("Supportato", "ok"), ("Giro automatico", "none"),
                                 ("Audio", "none")])
        self.assertEqual(window.game_setname.text(), "gigawing")
        self.assertTrue(window.game_summary.isHidden())   # supported and complete: no note
        self.assertFalse(window.details_button.isHidden())
        self.assertTrue(window.extract_button.property("primary"))
        self._select(window, "pacman")
        chips = [window.game_chips.itemAt(i).widget() for i in range(window.game_chips.count())]
        self.assertEqual([label.text() for label in chips if label is not None], ["Non ancora supportato"])
        self.assertEqual(window.game_title.text(), "pacman")
        self.assertEqual(window.game_setname.text(), "")
        self.assertIn("profilo bozza", window.game_summary.text())
        self.assertTrue(window.details_button.isHidden())

    def test_banner_reports_missing_paths(self):
        window = self._window()
        window.mame_path.setText(str(self.root / "missing"))
        window._update_settings_banner()
        self.assertTrue(window.settings_banner.isVisibleTo(window))
        self.assertIn("mame.exe", window.settings_banner.text())

    def test_sessions_table_columns_and_delete(self):
        self._session("gigawing_capture_20261130_211355", 9000)
        tour = self._session(
            "gigawing_tour_ruby", 126180,
            tour_log="level value 0 (level 1) from frame 3745\nlevel value 1 (level 2) from frame 16260\n",
        )
        self._session("19xx_capture_x", 10, setname="19xx")
        window = self._window()
        self._select(window, "gigawing")
        self.assertEqual(window.sessions.topLevelItemCount(), 2)
        rows = {window.sessions.topLevelItem(i).text(0): window.sessions.topLevelItem(i) for i in range(2)}
        row = rows["gigawing_tour_ruby"]
        self.assertEqual(row.text(2), "Giro automatico")
        self.assertEqual(row.text(3), "126,180")
        self.assertEqual(row.text(5), "1, 2")
        self.assertEqual(rows["gigawing_capture_20261130_211355"].text(2), "Demo")
        self.assertTrue(window.delete_session_button.isEnabled())       # the latest one is ticked: selected too
        window.sessions.clearSelection()
        self.assertFalse(window.delete_session_button.isEnabled())
        row.setSelected(True)
        self.assertTrue(window.delete_session_button.isEnabled())
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            window.delete_selected_sessions()
        self.assertFalse(tour.exists())
        self.assertEqual(window.sessions.topLevelItemCount(), 1)

    def test_sources_of_the_sheets_are_ticked_and_stretches_warn(self):
        for name in ("gigawing_tour_a", "gigawing_tour_b", "gigawing_capture_c", "gigawing_tour_a_stretch_5-9"):
            self._session(name, 10)
        window = self._window()
        output = Path(window._output_directory()) / "gigawing" / "sprites"
        output.mkdir(parents=True)
        (output / "cps2_report.json").write_text(json.dumps(
            {"sessions": [{"session": "gigawing_tour_a"}, {"session": "gigawing_tour_b"}]}), encoding="utf-8")
        self._select(window, "gigawing")

        def ticked():
            return sorted(path.name for path in window._checked_sessions())

        self.assertEqual(ticked(), ["gigawing_tour_a", "gigawing_tour_b"])
        window._populate_sessions(select_name="gigawing_tour_a_stretch_5-9")             # a stretch just captured
        self.assertEqual(ticked(), ["gigawing_tour_a", "gigawing_tour_b"])
        window._populate_sessions(select_name="gigawing_capture_c")
        self.assertEqual(ticked(), ["gigawing_capture_c"])
        for item in window._session_items():
            item.setCheckState(0, Qt.CheckState.Checked if "_stretch_" in item.text(0) else Qt.CheckState.Unchecked)
        self.assertEqual(ticked(), ["gigawing_tour_a_stretch_5-9"])
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as question, \
                patch.object(window, "_start_job") as start:
            window.extract_graphics()
        self.assertIn("senza i fondali", question.call_args.args[2])
        start.assert_not_called()

    def test_highlighted_and_ticked_sessions_are_the_same(self):
        for name in ("a", "b", "c"):
            self._session(f"gigawing_capture_{name}", 10)
        window = self._window()
        window.resize(1300, 900)
        window.show()
        self._select(window, "gigawing")
        table = window.sessions
        QApplication.processEvents()

        def click(row, x=None, key=Qt.KeyboardModifier.NoModifier):
            rect = table.visualItemRect(table.topLevelItem(row))
            point = rect.center()
            point.setX(rect.left() + x if x is not None else table.columnViewportPosition(2) + 5)
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, key, point)

        def state():
            items = [table.topLevelItem(row) for row in range(3)]
            ticked = [item.checkState(0) == Qt.CheckState.Checked for item in items]
            self.assertEqual(ticked, [item.isSelected() for item in items])
            self.assertEqual(len(window._checked_sessions()), sum(ticked))
            return [row for row in range(3) if ticked[row]]

        self.assertEqual(len(state()), 1)                                   # the latest session
        click(1)
        self.assertEqual(state(), [1])
        click(2, key=Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(state(), [1, 2])
        box = next(x for x in range(40) if table.box_item(
            table.visualItemRect(table.topLevelItem(0)).topLeft() + QPoint(x, 8)))
        click(0, box + 3)
        self.assertEqual(state(), [0, 1, 2])
        click(1, box + 3)
        self.assertEqual(state(), [0, 2])
        click(1)
        self.assertEqual(state(), [1])
        table.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(state(), [0, 1])
        window.close()

    def test_animations_can_be_extracted_from_a_demo(self):
        path = self._session("gigawing_capture_a", 10)
        window = self._window()
        self._select(window, "gigawing")
        plan, reason = window._stretch_plan(path)
        self.assertEqual((plan["kind"], plan["source"], plan["clean_nvram"], reason), ("demo", path, False, ""))
        (path / "capture.json").write_text('{"clean_nvram": true}', encoding="utf-8")
        stretch = path.with_name(path.name + "_stretch_100-200")
        plan, _ = window._stretch_plan(stretch)              # a stretch of the demo: the demo is played again
        self.assertEqual((plan["source"], plan["clean_nvram"]), (path, True))
        window.sessions.topLevelItem(0).setSelected(True)
        self.assertTrue(window.stretch_button.isEnabled())

    def test_delete_is_cancelled_without_confirmation(self):
        path = self._session("gigawing_capture_a", 10)
        window = self._window()
        self._select(window, "gigawing")
        window.sessions.topLevelItem(0).setSelected(True)
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            window.delete_selected_sessions()
        self.assertTrue(path.exists())

    def test_tour_button_runs_capture_with_the_tour_script(self):
        calls, packs = [], []

        def fake_run_process(command, _cwd, _log, **kwargs):
            if "pack-session" in command:          # the new capture is compressed afterwards
                packs.append(command)
                return
            calls.append((command, kwargs.get("env")))
            name = command[command.index("-Name") + 1]
            session = self.project / "sessions" / name
            session.mkdir()
            (session / "manifest.json").write_text(json.dumps({
                "setname": "gigawing", "frames": 100,
                "frame_shares": [{"tag": ":objram1"}, {"tag": ":objram2"}],
                "sampled_frame_shares": [{"tag": ":gfxram"}, {"tag": ":cps_a_regs"}],
            }), encoding="utf-8")
            (session / "tour_log.txt").write_text("level value 0 (level 1) from frame 1\n", encoding="utf-8")

        window = self._window()
        self._select(window, "gigawing")
        self.assertTrue(window.tour_button.isEnabled())
        with (
            patch("pysg.app.run_process", side_effect=fake_run_process),
            patch("pysg.app.QInputDialog.getItem", return_value=("Ruby", True)),
        ):
            window.start_tour()
            self.assertTrue(window.cancel_button.isVisibleTo(window))
            self.assertTrue(window.worker.wait(5000))
            self.qt_app.processEvents()
        command, env = calls[0]
        self.assertTrue(command[command.index("-Script") + 1].endswith("shmup_tour.lua"))
        self.assertEqual(command[command.index("-Frames") + 1], "0")
        self.assertIn("-ShareEvery", command)
        self.assertTrue(command[command.index("-Name") + 1].startswith("gigawing_tour_ruby_"))
        self.assertEqual(env["SG_TOUR_LEVEL_ADDR"], "0xFF7341")
        self.assertEqual(env["SG_PLANE"], "1")
        self.assertEqual(len(packs), 1)
        self.assertEqual(packs[0][-1], str(self.project / "sessions" / command[command.index("-Name") + 1]))
        self.assertEqual(window.sessions.topLevelItem(0).text(2), "Giro automatico")
        self.assertEqual(window.sessions.topLevelItem(0).checkState(0), Qt.CheckState.Checked)
        self.assertFalse(window.cancel_button.isVisibleTo(window))

    def test_extraction_asks_before_replacing_sheets_of_other_sessions(self):
        self._session("gigawing_capture_new", 10)
        output = self.root / "output" / "gigawing" / "sprites"
        output.mkdir(parents=True)
        (output / "cps2_report.json").write_text(json.dumps({"sessions": [{"session": "gigawing_tour_old"}]}),
                                                 encoding="utf-8")
        window = self._window()
        self._select(window, "gigawing")
        window.sessions.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as question:
            window.extract_graphics()
        self.assertIsNone(window.worker)                        # declined: nothing started
        text = question.call_args.args[2]
        self.assertIn("gigawing_tour_old", text)
        self.assertIn("altre sessioni", text)

    def test_tour_button_hidden_without_tour_profile(self):
        window = self._window()
        self._select(window, "pacman")
        self.assertTrue(window.tour_button.isHidden())


class CapturePreviewTests(unittest.TestCase):
    def test_latest_screenshot_of_a_running_capture(self) -> None:
        import json
        import tempfile

        from pysg.app import read_capture_preview

        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder)
            self.assertIsNone(read_capture_preview(session))                 # nothing written yet
            (session / "shots").mkdir()
            pixel = (0xFF336699).to_bytes(4, "little")
            (session / "shots" / "000300.argb").write_bytes(pixel * 4 * 2)  # 4 x 2 pixels
            info = {"frame": 300, "shot": "shots/000300.argb", "width": 4, "height": 2,
                    "reads": {"level": 1, "user_mode": 2}}
            (session / "preview.json").write_text(json.dumps(info), encoding="utf-8")
            preview = read_capture_preview(session)
            self.assertEqual((preview["frame"], preview["level"], preview["user_mode"]), (300, 1, 2))
            self.assertEqual((preview["image"].width(), preview["image"].height()), (4, 2))
            self.assertEqual(preview["image"].pixelColor(0, 0).name(), "#336699")
            (session / "shots" / "000300.argb").write_bytes(pixel * 3)       # incomplete picture: ignored
            self.assertIsNone(read_capture_preview(session))


class NativePathTests(unittest.TestCase):
    def test_folders_use_windows_separators(self) -> None:
        from pysg.app import native_path

        self.assertEqual(native_path("D:/Games/MAME"), r"D:\Games\MAME")
        self.assertEqual(native_path(r"D:\Games\MAME\roms"), r"D:\Games\MAME\roms")
        self.assertEqual(native_path(" D:/Games/BridgeM1/ "), r"D:\Games\BridgeM1")
        self.assertEqual(native_path(""), "")
        self.assertEqual(native_path(None), "")


if __name__ == "__main__":
    unittest.main()

