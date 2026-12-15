import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem, QMessageBox

from pysg import app as app_module
from pysg.app import MainWindow
from pysg.profile_drafts import (
    load_profile_drafts,
    missing_roms,
    optional_bios_roms,
    parse_mame_title,
    romset_is_verified,
    pld_roms,
    rom_problems,
    romset_runs_anyway,
    romset_runs_with_default_bios,
    save_profile_drafts,
)


class ProfileDraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        # These tests cover the draft / experimental CPS-2 flow with 19xx as the example game, so they run
        # against the real profiles without the supported 19xx profile.
        from pysg import app

        profiles = {name: profile for name, profile in app.load_profiles().items() if name != "19xx"}
        patcher = patch("pysg.app.load_profiles", return_value=profiles)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_parse_mame_listfull_title_for_selected_set(self):
        output = (
            "Name:             Description:\n"
            '19xx              "19XX: The War Against Destiny (Europe 960104)"\n'
        )

        self.assertEqual(
            parse_mame_title(output, "19xx"),
            "19XX: The War Against Destiny (Europe 960104)",
        )
        self.assertIsNone(parse_mame_title(output, "unknown"))

    def test_rom_verification_requires_success_for_the_requested_set(self):
        self.assertTrue(romset_is_verified("19xx", 0, "romset 19xx is good\n"))
        self.assertFalse(romset_is_verified("19xx", 2, "romset 19xx is good\n"))
        self.assertFalse(romset_is_verified("19xx", 0, "romset 19xx is bad\n"))
        # CPS-2 set dumped before MAME needed the key: explained to the user
        from pysg.app import rom_hint

        key_only = "progear     : progear.key (20 bytes) - NOT FOUND\nromset progear is bad\n"
        self.assertIn("progear.key", rom_hint("progear", key_only))
        self.assertEqual(rom_hint("progear", key_only + "progear : pga.01 - INCORRECT CHECKSUM\n"), "")
        self.assertEqual(rom_hint("19xx", "romset 19xx is good\n"), "")
        # best available dump: only undumped chips (PALs) are missing and MAME runs the game (bublbobl)
        self.assertTrue(romset_is_verified(
            "bublbobl", 0,
            "bublbobl    : pal16l8.bin (1 bytes) - NOT FOUND - NO GOOD DUMP KNOWN\n"
            "romset bublbobl is best available\n1 romsets found, 1 were OK.",
        ))

    def test_missing_alternative_bios_versions_do_not_block_the_set(self):
        # Neo Geo style: ~30 BIOS versions, the game boots with the default one (mslug, MAME 0.282)
        listxml = """<mame><machine name="mslug" romof="neogeo">
            <biosset name="euro" description="Europe MVS (Ver. 2)" default="yes"/>
            <biosset name="us-v2" description="US MVS (4 slot, Ver 2)"/>
            <rom name="sp-s2.sp1" bios="euro" size="131072" crc="9036d879"/>
            <rom name="sp1-u2" bios="us-v2" size="131072" crc="62f021f4"/>
            <rom name="201-c1.c1" size="4194304" crc="72813676"/>
        </machine><machine name="alpha_8921" isdevice="yes"/></mame>"""
        optional = (
            "mslug       : sp1-u2 (131072 bytes) - NOT FOUND (neogeo)\n"
            "romset mslug [neogeo] is bad\n"
        )
        self.assertEqual(missing_roms("mslug", optional), ["sp1-u2"])
        self.assertEqual(optional_bios_roms("mslug", listxml), {"sp1-u2"})
        self.assertTrue(romset_runs_with_default_bios("mslug", optional, listxml))
        for blocking in (
            "mslug       : sp-s2.sp1 (131072 bytes) - NOT FOUND (neogeo)\n",    # default BIOS
            "mslug       : 201-c1.c1 (4194304 bytes) - NOT FOUND\n",            # game ROM
        ):
            self.assertFalse(romset_runs_with_default_bios("mslug", optional + blocking, listxml))
        self.assertFalse(romset_runs_with_default_bios(
            "mslug", optional + "mslug       : 201-p1.p1 - INCORRECT CHECKSUM:\n", listxml))
        self.assertFalse(romset_runs_with_default_bios("mslug", "romset mslug is bad\n", listxml))

    def test_differing_pal_dumps_do_not_block_the_set_missing_ones_do(self):
        # Cadillacs and Dinosaurs (MAME 0.282): one PAL dump of another length, MAME warns and runs the game
        listxml = """<mame><machine name="dino">
            <rom name="cde_23a.8f" size="524288" crc="8f4e585e" region="maincpu"/>
            <rom name="buf1" size="279" crc="eb122de7" region="aboardplds"/>
            <rom name="ioc1.ic1" size="260" crc="a399772d" region="cboardplds"/>
        </machine></mame>"""
        wrong_pal = "dino        : ioc1.ic1 (260 bytes) - INCORRECT LENGTH: 279 bytes\nromset dino is bad\n"
        self.assertEqual(pld_roms("dino", listxml), {"buf1", "ioc1.ic1"})
        self.assertEqual(rom_problems("dino", wrong_pal), {"ioc1.ic1": "INCORRECT LENGTH: 279 bytes"})
        self.assertEqual(romset_runs_anyway("dino", wrong_pal, listxml), "pld")
        # a missing PAL stops MAME ("Required files are missing"), a wrong program ROM is a real problem
        self.assertIsNone(romset_runs_anyway("dino", "dino : buf1 (279 bytes) - NOT FOUND\n", listxml))
        self.assertIsNone(romset_runs_anyway(
            "dino", wrong_pal + "dino : cde_23a.8f (524288 bytes) - INCORRECT CHECKSUM:\n", listxml))
        self.assertIsNone(romset_runs_anyway("dino", "romset dino is bad\n", listxml))

    def test_profile_drafts_round_trip_without_changing_supported_profiles(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "games" / "profile_drafts.json"
            draft = {
                "setname": "19xx",
                "title": "19XX",
                "status": "draft",
                "capture_frames": 12000,
                "rom_status": "verified",
            }

            save_profile_drafts(path, {"19xx": draft})

            self.assertEqual(load_profile_drafts(path), {"19xx": draft})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [draft])
            self.assertEqual(load_profile_drafts(path.with_name("missing.json")), {})

    def test_ui_saves_verified_profile_as_draft_without_enabling_extraction(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            mame_dir = root / "mame"
            rom_dir = root / "roms"
            mame_dir.mkdir()
            rom_dir.mkdir()
            (mame_dir / "mame.exe").touch()
            drafts_path = root / "profile_drafts.json"
            metadata = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='19xx              "19XX: The War Against Destiny (Europe 960104)"\n',
            )
            verification = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="romset 19xx is good\n1 romsets found, 1 were OK.\n",
            )
            with (
                patch("pysg.app.PROFILE_DRAFTS_FILE", drafts_path),
                patch.object(MainWindow, "scan_roms"),
                patch("pysg.app.subprocess.run", side_effect=[metadata, verification]),
                patch(
                    "pysg.app.QInputDialog.getText",
                    return_value=("19XX: The War Against Destiny", True),
                ),
            ):
                window = MainWindow()
                try:
                    window.mame_path.setText(str(mame_dir))
                    window.rom_path.setText(str(rom_dir))
                    item = QListWidgetItem("19xx")
                    item.setData(Qt.ItemDataRole.UserRole, "19xx")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)

                    self.assertTrue(window.create_profile_button.isEnabled())
                    self.assertFalse(window.create_profile_button.isHidden())
                    window.create_profile_draft()

                    draft = load_profile_drafts(drafts_path)["19xx"]
                    self.assertEqual(draft["title"], "19XX: The War Against Destiny")
                    self.assertEqual(draft["rom_status"], "verified")
                    self.assertEqual(draft["capture_frames"], 12000)
                    self.assertEqual(item.text(), "19XX: The War Against Destiny  (19xx)")
                    self.assertEqual(item.data(Qt.ItemDataRole.UserRole + 1), "draft")
                    self.assertIn("profilo in bozza", item.toolTip())
                    self.assertFalse(window.capture_button.isEnabled())
                    self.assertFalse(window.extract_button.isEnabled())
                    self.assertFalse(window.audio_button.isEnabled())
                finally:
                    window.close()
                    self.qt_app.processEvents()

    def test_ui_records_then_replays_cps2_game_and_enables_experimental_extraction(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project_dir = root / "project"
            mame_dir = root / "mame"
            rom_dir = root / "roms"
            project_dir.mkdir()
            mame_dir.mkdir()
            rom_dir.mkdir()
            (mame_dir / "mame.exe").touch()
            drafts_path = root / "profile_drafts.json"
            session_dir = project_dir / "sessions"
            inp_dir = mame_dir / "inp"
            save_profile_drafts(
                drafts_path,
                {
                    "19xx": {
                        "setname": "19xx",
                        "title": "19XX",
                        "status": "draft",
                        "rom_status": "verified",
                        "hardware_analysis": {
                            "status": "completed",
                            "candidates": [{"id": "capcom_cps2", "name": "Capcom CPS-2"}],
                        },
                    }
                },
            )
            commands = []

            def fake_run_process(command, _cwd, _log, **_kwargs):
                commands.append(command)
                if "-Record" in command:
                    name = command[command.index("-Record") + 1]
                    (inp_dir / f"{name}.inp").write_bytes(b"recorded input")
                elif "-Playback" in command:
                    name = command[command.index("-Playback") + 1]
                    output = session_dir / name
                    output.mkdir(parents=True)
                    (output / "manifest.json").write_text(
                        json.dumps(
                            {
                                "setname": "19xx",
                                "frames": 1,
                                "frame_shares": [
                                    {"tag": ":objram1"},
                                    {"tag": ":objram2"},
                                ],
                                "sampled_frame_shares": [{"tag": ":gfxram"}, {"tag": ":cps_a_regs"}],
                            }
                        ),
                        encoding="utf-8",
                    )
                    (output / "frames.jsonl").write_text('{"frame":1}\n', encoding="utf-8")

            with (
                patch("pysg.app.ROOT", project_dir),
                patch("pysg.app.PROFILE_DRAFTS_FILE", drafts_path),
                patch.object(MainWindow, "scan_roms"),
                patch.object(MainWindow, "_save_settings"),
                patch(
                    "pysg.app.QMessageBox.question",
                    return_value=QMessageBox.StandardButton.Ok,
                ) as confirmation_dialog,
                patch("pysg.app.run_process", side_effect=fake_run_process),
            ):
                window = MainWindow()
                try:
                    window.mame_path.setText(str(mame_dir))
                    window.rom_path.setText(str(rom_dir))
                    window.output_path.setText(str(root / "output"))
                    item = QListWidgetItem("19xx")
                    item.setData(Qt.ItemDataRole.UserRole, "19xx")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)

                    self.assertTrue(window.record_button.isEnabled())
                    # CPS-2 family defaults (hardware_profiles.json app_profile) make headless capture available
                    self.assertTrue(window.capture_button.isEnabled())
                    self.assertIn("parametri della famiglia", window.game_summary.text())
                    self.assertIn("richiedono un profilo del gioco", window.game_summary.text())
                    window.record_gameplay()
                    confirmation_text = confirmation_dialog.call_args.args[2]
                    self.assertIn("Ctrl sinistro = pulsante 1", confirmation_text)
                    # the game-specific note on the buttons comes from the profile (controls_note), not the code
                    self.assertNotIn("bomba", confirmation_text)
                    worker = window.worker
                    self.assertIsNotNone(worker)
                    self.assertTrue(worker.wait(5000))
                    self.qt_app.processEvents()

                    self.assertEqual(len(commands), 3)
                    self.assertIn("-Record", commands[0])
                    self.assertIn("-Playback", commands[1])
                    # then the replayed session is compressed (session format v2)
                    self.assertIn("pack-session", commands[2])
                    commands = commands[:2]
                    for command in commands:
                        self.assertIn("-RomPath", command)
                        self.assertEqual(command[command.index("-RomPath") + 1], str(rom_dir))
                    playback = commands[1]
                    self.assertEqual(playback[playback.index("-SampleEvery") + 1], "60")
                    self.assertEqual(playback[playback.index("-ShareEvery") + 1], "5")
                    self.assertNotIn("-AutoCheat", commands[0])  # no cheats for a family draft
                    self.assertEqual(window.sessions.topLevelItemCount(), 1)
                    row = window.sessions.topLevelItem(0)
                    self.assertEqual(row.text(2), "Partita")
                    self.assertEqual(row.text(3), "1")
                    self.assertEqual(row.checkState(0), Qt.CheckState.Checked)
                    self.assertTrue(window.extract_button.isEnabled())
                    self.assertEqual(window.extract_button.text(), "Genera sprite sheet")

                    name = playback[playback.index("-Name") + 1]

                    def fake_pysg(arguments, _log, *_rest):
                        published = Path(arguments[arguments.index("--output-root") + 1]) / "19xx" / "sprites"
                        published.mkdir(parents=True, exist_ok=True)
                        (published / "cps2_report.json").write_text(
                            json.dumps(
                                {
                                    "sessions": [{"session": name}],
                                    "observed_object_patterns": 5,
                                    "patterns_with_palette_variants": 0,
                                    "tilemaps": {"status": "no_gfxram_samples", "layers": {}},
                                    "scene_validation": {
                                        name: {
                                            "status": "validated",
                                            "exact_rgb_matches": 9,
                                            "screen_pixels": 10,
                                            "screenshots_validated": 1,
                                        }
                                    },
                                }
                            ),
                            encoding="utf-8",
                        )

                    with patch.object(MainWindow, "_run_pysg", side_effect=fake_pysg) as run_pysg:
                        window.extract_graphics()
                        worker = window.worker
                        self.assertIsNotNone(worker)
                        self.assertTrue(worker.wait(5000))
                        self.qt_app.processEvents()

                    self.assertEqual(
                        run_pysg.call_args.args[0],
                        [
                            "cps2", str(session_dir / name), "--output-root", str(root / "output"),
                            "--scale", "2", "--sample-every", "5", "--validate",
                        ],
                    )
                    state = json.loads((session_dir / name / "processing.json").read_text(encoding="utf-8"))
                    self.assertIn("Scena: 90.00% su 1 schermate", state["graphics"]["last_success"]["summary"])
                    graphics = window.sessions.topLevelItem(0).text(len(app_module.SESSION_COLUMNS) - 1)
                    self.assertTrue(graphics.startswith("Completata"), graphics)
                    self.assertIn("Scena: 90.00%", graphics)
                finally:
                    window.close()
                    self.qt_app.processEvents()


if __name__ == "__main__":
    unittest.main()
