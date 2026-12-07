import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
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


class MoveProbeTests(unittest.TestCase):
    FAMILY = {"id": "snk_neogeo", "app_profile": {"graphics": "neogeo"},
              "probe": {"player": {"moveset": "idle:240,right:240", "play_at": 2400}}}

    def test_needs_the_player_address_and_the_family_moveset(self):
        profile = {"graphics": "neogeo", "hardware_profile": "snk_neogeo", "player": {"x": "0x100462"}}
        self.assertEqual(app.move_probe(profile, [self.FAMILY])["play_at"], 2400)
        self.assertTrue(app.moves_available(profile, [self.FAMILY]))
        self.assertFalse(app.moves_available({**profile, "player": {}}, [self.FAMILY]))
        no_moveset = {**self.FAMILY, "probe": {}}
        self.assertFalse(app.moves_available(profile, [no_moveset]))
        self.assertFalse(app.moves_available(None, [self.FAMILY]))

    def test_player_search_until_the_player_is_known(self):
        family = {**self.FAMILY, "probe": {"work_ram": "0x100000-0x10FFFF", **self.FAMILY["probe"]}}
        profile = {"graphics": "neogeo", "hardware_profile": "snk_neogeo"}
        self.assertTrue(app.player_search_available(profile, [family]))
        self.assertFalse(app.player_search_available({**profile, "player": {"x": "0x100462"}}, [family]))
        self.assertFalse(app.player_search_available(profile, [self.FAMILY]))        # no work RAM: no probe
        self.assertFalse(app.player_search_available(None, [family]))

    def test_second_player_when_the_family_has_its_inputs(self):
        probe = {"work_ram": "0x100000-0x10FFFF", "player": {**self.FAMILY["probe"]["player"], "p2": {"keys": {}}}}
        family = {**self.FAMILY, "probe": probe}
        profile = {"graphics": "neogeo", "hardware_profile": "snk_neogeo"}
        self.assertEqual(app.searchable_players(profile, [family]), [1, 2])
        found_p1 = {**profile, "player": {"x": "0x100462"}}
        self.assertEqual(app.searchable_players(found_p1, [family]), [2])               # the button stays
        self.assertEqual(app.movable_players(found_p1, [family]), [1])
        both = {**profile, "player": {"x": "0x100462", "p2": {"x": "0x100502"}}}
        self.assertFalse(app.player_search_available(both, [family]))
        self.assertEqual(app.movable_players(both, [family]), [1, 2])
        only_p2 = {**profile, "player": {"p2": {"x": "0x100502"}}}
        self.assertEqual(app.movable_players(only_p2, [family]), [2])
        self.assertTrue(app.moves_available(only_p2, [family]))
        self.assertEqual(app.movable_players(both, [self.FAMILY]), [1])                 # no p2 inputs

    def test_player_file_completes_the_profile(self):
        from pysg import game_data

        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(game_data.load_player("mslug2", folder), {})
            self.assertIsNone(game_data.with_player(None, "mslug2", folder))
            path = game_data.save_player("mslug2", {"x": "0x100462", "y": "0x100464"}, folder)
            self.assertEqual(path, Path(folder) / "local" / "mslug2" / "player.json")
            game_data.save_player("mslug2", {"x": "0x100470"}, folder)               # y kept
            self.assertEqual(game_data.load_player("mslug2", folder), {"x": "0x100470", "y": "0x100464"})
            profile = {"graphics": "neogeo", "player": {"x": "0x1", "vulnerable": "0x100485=0"}}
            self.assertEqual(game_data.with_player(profile, "mslug2", folder)["player"],
                             {"x": "0x100470", "y": "0x100464", "vulnerable": "0x100485=0"})
            game_data.save_player("mslug2", {"x": "0x100518"}, folder, player=2)      # player 2 under "p2"
            merged = game_data.with_player({"player": {"p2": {"vulnerable": "0x1015BF=0"}}}, "mslug2", folder)
            self.assertEqual(merged["player"]["p2"], {"x": "0x100518", "vulnerable": "0x1015BF=0"})
            self.assertEqual(merged["player"]["x"], "0x100470")

    def test_moveset_sessions_have_their_kind(self):
        self.assertEqual(app.session_kind("mslug_moveset_pistol_20261206_101010"), "Movimenti")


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

    def test_activity_bar_switches_views_and_hides_the_panels(self):
        window = self._window()
        bar = window.activity_bar
        self.assertEqual(list(bar.buttons), ["games", "sessions", "sprites", "audio", "animations", "log", "settings"])
        self.assertIs(window.settings_button, bar.buttons["settings"])
        self.assertEqual([window.result_tabs.tabText(i) for i in range(window.result_tabs.count())],
                         ["Sessioni", "Sprite", "Audio", "Animazioni"])               # the log is in the bottom panel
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
        window.toggle_bottom_panel()                                   # Ctrl+J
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
        self.assertEqual(chips, [("CPS-2", "family"), ("Supportato", "ok"), ("Giro automatico", "none")])
        self.assertTrue(window.extract_button.property("primary"))
        self._select(window, "pacman")
        chips = [window.game_chips.itemAt(i).widget() for i in range(window.game_chips.count())]
        self.assertEqual([label.text() for label in chips if label is not None], ["Non ancora supportato"])
        self.assertEqual(window.game_title.text(), "pacman")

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
        self.assertFalse(window.delete_session_button.isEnabled())
        row.setSelected(True)
        self.assertTrue(window.delete_session_button.isEnabled())
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            window.delete_selected_sessions()
        self.assertFalse(tour.exists())
        self.assertEqual(window.sessions.topLevelItemCount(), 1)

    def test_delete_is_cancelled_without_confirmation(self):
        path = self._session("gigawing_capture_a", 10)
        window = self._window()
        self._select(window, "gigawing")
        window.sessions.topLevelItem(0).setSelected(True)
        with patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            window.delete_selected_sessions()
        self.assertTrue(path.exists())

    def test_tour_button_runs_capture_with_the_tour_script(self):
        calls = []

        def fake_run_process(command, _cwd, _log, **kwargs):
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
        self.assertEqual(window.sessions.topLevelItem(0).text(2), "Giro automatico")
        self.assertEqual(window.sessions.topLevelItem(0).checkState(0), Qt.CheckState.Checked)
        self.assertFalse(window.cancel_button.isVisibleTo(window))

    def test_moves_button_runs_the_move_probe(self):
        calls = []

        def fake_run_pysg(arguments, _log, _progress=None, _tree=None):
            calls.append(arguments)

        (self.roms / "mslug.zip").touch()
        window = self._window()
        window.profiles["mslug"] = {**window.profiles["mslug"], "player": {"x": "0x100462"}}
        self._select(window, "mslug")
        self.assertTrue(window.moves_button.isVisibleTo(window))
        self.assertTrue(window.moves_button.isEnabled())
        with (
            patch.object(window, "_run_pysg", side_effect=fake_run_pysg),
            patch("pysg.app.QInputDialog.getItem", return_value=("Shotgun", True)),
            patch("pysg.app.disk_space.shortage", return_value=None),
        ):
            window.capture_moves()
            self.assertTrue(window.worker.wait(5000))
            self.qt_app.processEvents()
        arguments = calls[0]
        self.assertEqual(arguments[:2], ["moveset", "mslug"])
        self.assertTrue(arguments[arguments.index("--name") + 1].startswith("mslug_moveset_shotgun_"))
        self.assertEqual(arguments[arguments.index("--choice") + 1], "1")
        self.assertEqual(arguments[arguments.index("--player") + 1], "1")             # the only one known
        self.assertIn("--output-root", arguments)
        self.assertIs(window.result_tabs.currentWidget(), window.animation_panel)

    def test_find_player_button_saves_and_shows_moves(self):
        calls = []
        (self.roms / "mslug.zip").touch()
        window = self._window()
        profile = {key: value for key, value in window.profiles["mslug"].items() if key != "player"}
        window.profiles["mslug"] = profile
        with patch("pysg.app.game_data.load_player", return_value={}):
            self._select(window, "mslug")
            self.assertTrue(window.find_player_button.isVisibleTo(window))
            self.assertFalse(window.moves_button.isVisibleTo(window))
            with (
                patch.object(window, "_run_pysg", side_effect=lambda arguments, *_: calls.append(arguments)),
                patch("pysg.app.QInputDialog.getItem", return_value=("Giocatore 2", True)) as ask,
            ):
                window.find_player()
                self.assertTrue(window.worker.wait(5000))
                self.qt_app.processEvents()
        self.assertEqual(calls[0][:2], ["find-player", "mslug"])
        self.assertIn("--save", calls[0])
        self.assertEqual(calls[0][calls[0].index("--family") + 1], "snk_neogeo")
        self.assertEqual(ask.call_args.args[3], ["Giocatore 1", "Giocatore 2"])
        self.assertEqual(calls[0][calls[0].index("--player") + 1], "2")
        with patch("pysg.app.game_data.load_player", return_value={"x": "0x100462"}):
            window._set_actions_enabled(True)
            self.assertTrue(window.find_player_button.isVisibleTo(window))             # player 2 still to find
            self.assertTrue(window.moves_button.isVisibleTo(window))
        with patch("pysg.app.game_data.load_player", return_value={"x": "0x100462", "p2": {"x": "0x100502"}}):
            window._set_actions_enabled(True)
            self.assertFalse(window.find_player_button.isVisibleTo(window))
            self.assertTrue(window.moves_button.isVisibleTo(window))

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

