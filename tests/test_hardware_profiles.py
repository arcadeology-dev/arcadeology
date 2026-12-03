import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidgetItem

from pysg.app import MainWindow
from pysg.hardware_profiles import (
    load_hardware_profiles,
    match_hardware_profiles,
    parse_mame_machine_xml,
    summarize_mame_inventory,
)
from pysg.profile_drafts import load_profile_drafts, save_profile_drafts


class HardwareProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        # The hardware-analysis UI flow is exercised on 19xx as an unsupported draft game.
        from pysg import app

        profiles = {name: profile for name, profile in app.load_profiles().items() if name != "19xx"}
        patcher = patch("pysg.app.load_profiles", return_value=profiles)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_machine_xml_extracts_driver_devices_and_rom_regions(self):
        xml = """<?xml version="1.0"?>
<mame>
  <machine name="19xx" sourcefile="capcom/cps2.cpp">
    <description>19XX: The War Against Destiny</description>
    <rom name="main.bin" size="4096" region="maincpu"/>
    <rom name="gfx1.bin" size="8192" region="gfx"/>
    <rom name="gfx2.bin" size="2048" region="gfx"/>
    <device_ref name="qsound_hle"/>
    <chip type="cpu" tag="maincpu" name="Motorola 68000" clock="16000000"/>
  </machine>
</mame>"""

        machine = parse_mame_machine_xml(xml, "19xx")

        self.assertEqual(machine["sourcefile"], "capcom/cps2.cpp")
        self.assertEqual(machine["devices"], ["qsound_hle"])
        self.assertEqual(
            machine["regions"],
            [
                {"tag": "gfx", "rom_count": 2, "rom_bytes": 10240},
                {"tag": "maincpu", "rom_count": 1, "rom_bytes": 4096},
            ],
        )

    def test_standard_profile_matches_exact_mame_driver_source(self):
        machine = {"sourcefile": "capcom/cps2.cpp"}
        profiles = [
            {
                "id": "capcom_cps2",
                "name": "Capcom CPS-2",
                "sourcefiles": ["capcom/cps2.cpp"],
            },
            {
                "id": "other",
                "name": "Other board",
                "sourcefiles": ["other/driver.cpp"],
            },
        ]

        self.assertEqual(
            match_hardware_profiles(machine, profiles),
            [
                {
                    "id": "capcom_cps2",
                    "name": "Capcom CPS-2",
                    "matched_sourcefile": "capcom/cps2.cpp",
                }
            ],
        )

    def test_hardware_profile_registry_is_loaded_from_json(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "hardware_profiles.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "id": "capcom_cps2",
                            "name": "Capcom CPS-2",
                            "sourcefiles": ["capcom/cps2.cpp"],
                        }
                    ]
                ),
                encoding="utf-8",
            )

            self.assertEqual(load_hardware_profiles(path)[0]["id"], "capcom_cps2")

    def test_inventory_summary_requires_completed_snapshot(self):
        report = """system: 19xx (19XX) parent=nil
== devices
:maincpu m68000
:audiocpu z80
== regions
:gfx size=0x1000
== shares
:ram size=0x100
== palettes
:palette entries=2048
== screens
:screen 384x224
== address spaces
:maincpu program
snapshot al frame 1500
"""

        self.assertEqual(
            summarize_mame_inventory(report),
            {
                "devices": 2,
                "regions": 1,
                "shares": 1,
                "palettes": 1,
                "screens": 1,
                "address_spaces": 1,
            },
        )
        with self.assertRaisesRegex(ValueError, "did not complete"):
            summarize_mame_inventory(report.replace("snapshot al frame 1500\n", ""))

    def test_ui_analysis_matches_cps2_and_persists_inventory_report(self):
        xml = """<?xml version="1.0"?>
<mame>
  <machine name="19xx" sourcefile="capcom/cps2.cpp">
    <description>19XX: The War Against Destiny</description>
    <rom name="main.bin" size="4096" region="maincpu"/>
    <device_ref name="qsound_hle"/>
  </machine>
</mame>"""
        inventory = """system: 19xx (19XX) parent=nil
== devices
:maincpu m68000
== regions
:maincpu size=0x1000
== shares
:ram size=0x100
== palettes
:palette entries=2048
== screens
:screen 384x224
== address spaces
:maincpu program
snapshot al frame 1500
"""

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project = root / "project"
            mame = root / "MAME"
            roms = root / "roms"
            drafts_path = project / "games" / "profile_drafts.json"
            mame.mkdir()
            roms.mkdir()
            (mame / "mame.exe").touch()
            (project / "mame_probe").mkdir(parents=True)
            (project / "mame_probe" / "inventory.lua").touch()
            save_profile_drafts(
                drafts_path,
                {
                    "19xx": {
                        "setname": "19xx",
                        "title": "19XX",
                        "status": "draft",
                        "rom_status": "verified",
                        "capture_frames": 12000,
                    }
                },
            )

            def fake_run_process(command, _cwd, _log, **options):
                if "-listxml" in command:
                    options["output_lines"].extend(xml.splitlines())
                else:
                    output_dir = Path(options["env"]["SG_OUT"])
                    (output_dir / "inventory.txt").write_text(inventory, encoding="utf-8")

            with (
                patch("pysg.app.ROOT", project),
                patch("pysg.app.PROFILE_DRAFTS_FILE", drafts_path),
                patch.object(MainWindow, "scan_roms"),
                patch("pysg.app.run_process", side_effect=fake_run_process),
            ):
                window = MainWindow()
                try:
                    window.mame_path.setText(str(mame))
                    window.rom_path.setText(str(roms))
                    item = QListWidgetItem("19xx")
                    item.setData(Qt.ItemDataRole.UserRole, "19xx")
                    window.games.addItem(item)
                    window.games.setCurrentItem(item)
                    self.assertTrue(window.analyze_hardware_button.isEnabled())
                    self.assertFalse(window.analyze_hardware_button.isHidden())
                    with patch.object(window, "_save_settings"):
                        window.analyze_hardware()
                        worker = window.worker
                        self.assertIsNotNone(worker)
                        self.assertTrue(worker.wait(5000), "hardware analysis worker did not finish")
                    self.qt_app.processEvents()

                    saved_draft = load_profile_drafts(drafts_path)["19xx"]
                    analysis = saved_draft["hardware_analysis"]
                    self.assertEqual(analysis["candidates"][0]["id"], "capcom_cps2")
                    self.assertEqual(analysis["machine"]["sourcefile"], "capcom/cps2.cpp")
                    self.assertTrue(Path(analysis["report_path"]).is_file())
                    self.assertIn("Capcom CPS-2", window.game_summary.text())
                finally:
                    window.close()
                    self.qt_app.processEvents()


if __name__ == "__main__":
    unittest.main()
