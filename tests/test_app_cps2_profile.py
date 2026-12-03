import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem, QMessageBox

from pysg import app
from pysg.app import (
    MainWindow,
    auto_cheat_args,
    capture_sampling_args,
    check_captured_session,
    cps2_extraction_args,
)

SAMPLED_MANIFEST = {
    "setname": "19xx",
    "frames": 1,
    "frame_shares": [{"tag": ":objram1"}, {"tag": ":objram2"}],
    "sampled_frame_shares": [{"tag": ":gfxram"}, {"tag": ":cps_a_regs"}],
}


class Cps2ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_real_19xx_profile_samples_the_frame_before_every_screenshot(self):
        profile = app.load_profiles()["19xx"]
        every = profile["capture_sampling"]["every"]
        phase = profile["capture_sampling"]["phase"]

        self.assertEqual(profile["graphics"], "cps2")
        self.assertTrue(profile["audio"])
        self.assertEqual(profile["audio_auto"], "cps2_qsound")
        from pysg.cps2_audio import audio_config_exists

        self.assertTrue(audio_config_exists(environment.FIXTURES / "games" / "19xx"))
        # Screenshots every 300 frames (capture.ps1 default) need a :gfxram sample one frame earlier
        # and the object RAM saved SPRITE_LAG_FRAMES (2) frames earlier.
        from pysg.boards import capcom_cps2

        share_every = profile["capture_sampling"]["share_every"]
        share_phase = profile["capture_sampling"]["share_phase"]
        for shot in (300, 600, 6000, 12000):
            self.assertEqual((shot - capcom_cps2.TILEMAP_LAG_FRAMES - phase) % every, 0)
            self.assertEqual((shot - capcom_cps2.SPRITE_LAG_FRAMES - share_phase) % share_every, 0)

    def test_capture_sampling_args_follow_the_profile(self):
        self.assertEqual(capture_sampling_args({"setname": "gng"}), [])
        self.assertEqual(capture_sampling_args(None), [])
        self.assertEqual(
            capture_sampling_args({"capture_sampling": {"every": 60, "phase": 59}}),
            ["-SampleEvery", "60", "-SamplePhase", "59"],
        )
        with self.assertRaises(ValueError):
            capture_sampling_args({"setname": "x", "capture_sampling": {"every": 0}})
        self.assertEqual(
            capture_sampling_args({"capture_sampling": {"every": 60, "phase": 59, "share_every": 5, "share_phase": 3}}),
            ["-SampleEvery", "60", "-SamplePhase", "59", "-ShareEvery", "5", "-SharePhase", "3"],
        )
        with self.assertRaises(ValueError):
            capture_sampling_args({"setname": "x", "capture_sampling": {"every": 60, "share_every": 0}})

    def test_cps2_extraction_args_use_profile_options_and_output_root(self):
        profile = {"graphics_options": {"scale": 2, "sample_every": 5, "level_read": "level", "validate": True}}

        arguments = cps2_extraction_args(profile, [Path("s1"), Path("s2")], Path("out"))

        self.assertEqual(
            arguments,
            [
                "cps2", "s1", "s2", "--output-root", "out", "--scale", "2", "--sample-every", "5",
                "--level-read", "level", "--validate",
            ],
        )

    def test_verified_cps2_draft_gets_the_family_profile_as_experimental(self):
        from pysg.app import experimental_family_profile
        from pysg.hardware_profiles import load_hardware_profiles

        hardware = load_hardware_profiles(Path(app.HARDWARE_PROFILES_FILE))
        draft = {
            "title": "Giga Wing",
            "rom_status": "verified",
            "hardware_analysis": {"status": "completed", "candidates": [{"id": "capcom_cps2"}]},
        }

        profile = experimental_family_profile("gigawing", draft, hardware)

        self.assertEqual(profile["graphics"], "cps2")
        self.assertTrue(profile["experimental"])
        self.assertEqual(profile["setname"], "gigawing")
        self.assertEqual(capture_sampling_args(profile)[-4:], ["-ShareEvery", "5", "-SharePhase", "3"])
        self.assertIn("--validate", cps2_extraction_args(profile, [Path("s")], Path("o")))
        self.assertNotIn("level_read", profile["graphics_options"])  # level address is per game
        self.assertIsNone(experimental_family_profile("gigawing", {**draft, "rom_status": "incomplete"}, hardware))
        unmatched = {**draft, "hardware_analysis": {"status": "completed", "candidates": []}}
        self.assertIsNone(experimental_family_profile("gigawing", unmatched, hardware))

    def test_ui_extracts_audio_of_a_cps2_draft_with_automatic_setup(self):
        from pysg.profile_drafts import save_profile_drafts

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project_dir, mame_dir, rom_dir = root / "project", root / "mame", root / "roms"
            for path in (project_dir / "games", project_dir / "sessions", mame_dir, rom_dir):
                path.mkdir(parents=True)
            (mame_dir / "mame.exe").touch()
            bridge = root / "BridgeM1"
            (bridge / "lists" / "en").mkdir(parents=True)
            (bridge / "m1.xml").write_text(
                '<m1><game name="gwtest"><m1data stop="65280"/></game></m1>', encoding="utf-8"
            )
            (bridge / "lists" / "en" / "gwtest.lst").write_text("#001 Theme\n#002 Stage\n", encoding="utf-8")
            drafts_path = root / "profile_drafts.json"
            save_profile_drafts(drafts_path, {"gwtest": {
                "setname": "gwtest", "title": "GW test", "status": "draft", "rom_status": "verified",
                "hardware_analysis": {"status": "completed", "candidates": [{"id": "capcom_cps2"}]},
            }})
            commands, pysg_calls = [], []

            def fake_run_process(command, _cwd, _log, **kwargs):
                commands.append((command, kwargs.get("audio_total")))
                raw = project_dir / "sessions" / command[command.index("-Name") + 1]
                raw.mkdir(parents=True)
                (raw / "soundtest_log.txt").write_text("", encoding="utf-8")

            def fake_pysg(arguments, log, *_rest):
                pysg_calls.append(arguments)
                if arguments[0] == "cps2-audio-setup":
                    from pysg.__main__ import main as pysg_main
                    pysg_main(arguments)

            with (
                patch("pysg.app.ROOT", project_dir),
                patch("pysg.app.PROFILE_DRAFTS_FILE", drafts_path),
                patch.object(MainWindow, "scan_roms"),
                patch.object(MainWindow, "_save_settings"),
                patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes),
                patch("pysg.app.run_process", side_effect=fake_run_process),
                patch.object(MainWindow, "_run_pysg", side_effect=fake_pysg),
            ):
                window = MainWindow()
                try:
                    window.mame_path.setText(str(mame_dir))
                    window.rom_path.setText(str(rom_dir))
                    window.output_path.setText(str(root / "output"))
                    window.m1_path.setText(str(bridge))
                    item = QListWidgetItem("gwtest")
                    item.setData(Qt.ItemDataRole.UserRole, "gwtest")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)

                    self.assertTrue(window.audio_button.isEnabled())
                    window.extract_audio()
                    self.assertTrue(window.worker.wait(5000))
                    self.qt_app.processEvents()
                finally:
                    window.close()

            self.assertEqual(pysg_calls[0][:2], ["cps2-audio-setup", "gwtest"])
            self.assertEqual(pysg_calls[0][pysg_calls[0].index("--dir") + 1], str(project_dir / "local" / "gwtest"))
            self.assertTrue((project_dir / "local" / "gwtest" / "sound.json").is_file())
            command, total = commands[0]
            self.assertEqual(command[command.index("-Game") + 1], "gwtest")
            self.assertEqual(command[command.index("-RomPath") + 1], str(rom_dir))
            self.assertEqual(total, 2)
            self.assertEqual(pysg_calls[1][0], "audio")

    def test_real_gigawing_profile_has_cheats_levels_and_characters(self):
        profile = app.load_profiles()["gigawing"]

        self.assertEqual(profile["graphics"], "cps2")
        self.assertEqual(profile["graphics_options"]["level_read"], "level")
        self.assertEqual(profile["auto_cheats"]["choice_label"], "Personaggio")
        self.assertEqual(len(profile["auto_cheats"]["planes"]), 4)
        self.assertEqual(auto_cheat_args(profile, 3, 2), ["-AutoCheat", "-Level", "3", "-Plane", "2"])
        self.assertTrue((environment.FIXTURES / "games" / "gigawing" / "cheats.txt").is_file())
        self.assertTrue((Path(app.ROOT) / "mame_probe" / "shmup_tour.lua").is_file())

    def test_auto_cheat_args_follow_the_profile(self):
        profile = {"auto_cheats": {"levels": 7, "planes": ["Lightning", "Sinden", "Mosquito"]}}

        self.assertEqual(auto_cheat_args(profile, 1, None), ["-AutoCheat", "-Level", "1"])
        self.assertEqual(auto_cheat_args(profile, 7, 2), ["-AutoCheat", "-Level", "7", "-Plane", "2"])
        self.assertEqual(auto_cheat_args({"setname": "88games"}, 1, None), [])
        with self.assertRaises(ValueError):
            auto_cheat_args(profile, 8, None)
        with self.assertRaises(ValueError):
            auto_cheat_args(profile, 1, 3)
        self.assertTrue((environment.FIXTURES / "games" / "19xx" / "cheats.txt").is_file())

    def test_captured_cps2_session_must_contain_profile_samples(self):
        profile = {"graphics": "cps2", "capture_sampling": {"every": 60, "phase": 59}}
        check_captured_session(SAMPLED_MANIFEST, profile)
        check_captured_session({"frame_shares": []}, {"graphics": "m4"})
        without_samples = {**SAMPLED_MANIFEST, "sampled_frame_shares": []}
        with self.assertRaisesRegex(RuntimeError, "gfxram"):
            check_captured_session(without_samples, profile)
        with self.assertRaisesRegex(RuntimeError, "objram"):
            check_captured_session({**SAMPLED_MANIFEST, "frame_shares": []}, profile)

    def test_ui_records_19xx_with_sampling_and_generates_sheets_with_the_profile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project_dir, mame_dir, rom_dir = root / "project", root / "mame", root / "roms"
            for path in (project_dir, mame_dir, rom_dir):
                path.mkdir()
            (mame_dir / "mame.exe").touch()
            output_root = root / "output"
            session_dir = project_dir / "sessions"
            commands = []

            def fake_run_process(command, _cwd, _log, **_kwargs):
                commands.append(command)
                if "-Record" in command:
                    name = command[command.index("-Record") + 1]
                    (mame_dir / "inp").mkdir(exist_ok=True)
                    (mame_dir / "inp" / f"{name}.inp").write_bytes(b"recorded input")
                elif "-Playback" in command:
                    output = session_dir / command[command.index("-Playback") + 1]
                    output.mkdir(parents=True)
                    (output / "manifest.json").write_text(json.dumps(SAMPLED_MANIFEST), encoding="utf-8")
                    (output / "frames.jsonl").write_text('{"frame":1}\n', encoding="utf-8")

            def fake_pysg(arguments, _log, *_rest):
                published = Path(arguments[arguments.index("--output-root") + 1]) / "19xx" / "sprites"
                published.mkdir(parents=True, exist_ok=True)
                sessions = [Path(value).name for value in arguments[1:arguments.index("--output-root")]]
                (published / "cps2_report.json").write_text(
                    json.dumps(
                        {
                            "sessions": [{"session": name} for name in sessions],
                            "observed_object_patterns": 3,
                            "patterns_with_palette_variants": 1,
                            "tilemaps": {"status": "no_gfxram_samples", "layers": {}},
                            "scene_validation": {
                                name: {
                                    "status": "validated",
                                    "exact_rgb_matches": 10,
                                    "screen_pixels": 10,
                                    "screenshots_validated": 1,
                                }
                                for name in sessions
                            },
                        }
                    ),
                    encoding="utf-8",
                )

            with (
                patch("pysg.app.ROOT", project_dir),
                patch("pysg.app.PROFILE_DRAFTS_FILE", root / "profile_drafts.json"),
                patch.object(MainWindow, "scan_roms"),
                patch.object(MainWindow, "_save_settings"),
                patch("pysg.app.QMessageBox.question", return_value=QMessageBox.StandardButton.Ok),
                patch("pysg.app.run_process", side_effect=fake_run_process),
                patch("pysg.app.QInputDialog.getInt", return_value=(3, True)) as ask_level,
                patch("pysg.app.QInputDialog.getItem", return_value=("Sinden", True)),
            ):
                window = MainWindow()
                try:
                    window.mame_path.setText(str(mame_dir))
                    window.rom_path.setText(str(rom_dir))
                    window.output_path.setText(str(output_root))
                    item = QListWidgetItem("19xx")
                    item.setData(Qt.ItemDataRole.UserRole, "19xx")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)

                    self.assertTrue(window.record_button.isEnabled())
                    self.assertTrue(window.capture_button.isEnabled())
                    self.assertTrue(window.audio_button.isEnabled())
                    window.record_gameplay()
                    self.assertTrue(window.worker.wait(5000))
                    self.qt_app.processEvents()

                    self.assertEqual(ask_level.call_args.args[5], 7)  # max level from the profile
                    record = commands[0]
                    self.assertEqual(record[record.index("-Record") + 2:], ["-AutoCheat", "-Level", "3", "-Plane", "1"])
                    playback = commands[1]
                    self.assertIn("-Playback", playback)
                    self.assertNotIn("-AutoCheat", playback)  # capture.ps1 reapplies them from .sgcheat.json
                    self.assertEqual(playback[playback.index("-SampleEvery") + 1], "60")
                    self.assertEqual(playback[playback.index("-SamplePhase") + 1], "59")
                    self.assertEqual(playback[playback.index("-ShareEvery") + 1], "5")
                    self.assertEqual(playback[playback.index("-SharePhase") + 1], "3")
                    self.assertNotIn("-SampleEvery", commands[0])
                    self.assertEqual(window.extract_button.text(), "Genera sprite sheet")
                    self.assertTrue(window.extract_button.isEnabled())

                    with patch.object(MainWindow, "_run_pysg", side_effect=fake_pysg) as run_pysg:
                        window.extract_graphics()
                        self.assertTrue(window.worker.wait(5000))
                        self.qt_app.processEvents()

                    arguments = run_pysg.call_args.args[0]
                    name = playback[playback.index("-Name") + 1]
                    self.assertEqual(
                        arguments,
                        [
                            "cps2", str(session_dir / name), "--output-root", str(output_root),
                            "--scale", "2", "--sample-every", "5", "--level-read", "level", "--validate",
                        ],
                    )
                    state = json.loads((session_dir / name / "processing.json").read_text(encoding="utf-8"))
                    result = state["graphics"]["last_success"]
                    self.assertEqual(result["status"], "completed")
                    self.assertEqual(result["reports"], ["cps2_report.json"])
                    self.assertIn("Sprite: 3 pattern", result["summary"])
                    self.assertIn("Scena: 100.00% su 1 schermate", result["summary"])
                finally:
                    window.close()


if __name__ == "__main__":
    unittest.main()
