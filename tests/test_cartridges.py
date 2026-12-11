import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pysg import app
from pysg.cartridges import cartridge_systems, find_cartridges, read_software_list

FAMILIES = [
    {"id": "snk_neogeo", "name": "SNK Neo Geo (MVS)", "sourcefiles": ["neogeo/neogeo.cpp"],
     "cartridges": {"software_list": "neogeo", "system": "neogeo", "media": "cart1"},
     "app_profile": {"graphics": "neogeo", "audio": False, "audio_auto": "neogeo_latch",
                     "capture_sampling": {"share_every": 5, "share_phase": 4}}},
    {"id": "capcom_cps2", "name": "Capcom CPS-2", "sourcefiles": ["capcom/cps2.cpp"]},
]


def software_list(name="neogeo", entries=(("05_scrolling", "Parallax scrolling"),)):
    software = "".join(f'<software name="{entry}"><description>{title}</description></software>'
                       for entry, title in entries)
    return f'<?xml version="1.0"?>\n<softwarelist name="{name}" description="x">{software}</softwarelist>\n'


class CartridgeScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.roms = Path(self.temp.name)

    def test_the_families_declare_which_software_lists_they_read(self):
        self.assertEqual(cartridge_systems(FAMILIES),
                         {"neogeo": {"system": "neogeo", "media": "cart1", "hardware_profile": "snk_neogeo"}})
        # the real families file carries the Neo Geo cartridges
        families = app.load_hardware_profiles(app.HARDWARE_PROFILES_FILE)
        self.assertEqual(cartridge_systems(families)["neogeo"]["system"], "neogeo")

    def test_cartridges_are_found_next_to_their_list_in_a_subfolder(self):
        folder = self.roms / "homebrew"
        folder.mkdir()
        (folder / "neogeo.xml").write_text(software_list(entries=(("05_scrolling", "Parallax scrolling"),
                                                                  ("missing", "No zip"))), encoding="utf-8")
        (folder / "05_scrolling.zip").touch()
        found = find_cartridges(self.roms, FAMILIES)
        self.assertEqual(list(found), ["05_scrolling"])
        cartridge = found["05_scrolling"]
        self.assertEqual((cartridge.title, cartridge.system, cartridge.media, cartridge.folder),
                         ("Parallax scrolling", "neogeo", "cart1", folder))
        self.assertEqual(cartridge.capture_args(self.roms),
                         ["-Machine", "neogeo", "-Media", "cart1", "-HashPath", str(folder),
                          "-RomPath", f"{folder};{self.roms}"])

    def test_unknown_lists_and_other_files_are_ignored(self):
        (self.roms / "neogeo.xml").write_text("<mame/>", encoding="utf-8")
        (self.roms / "other").mkdir()
        (self.roms / "other" / "megadriv.xml").write_text(software_list("megadriv", (("game", "Game"),)),
                                                          encoding="utf-8")
        (self.roms / "other" / "game.zip").touch()
        broken = self.roms / "broken"
        broken.mkdir()
        (broken / "neogeo.xml").write_text("<softwarelist", encoding="utf-8")
        self.assertEqual(find_cartridges(self.roms, FAMILIES), {})
        self.assertEqual(read_software_list(broken / "neogeo.xml"), ("", []))

    def test_a_cartridge_gets_the_family_profile_without_audio(self):
        folder = self.roms / "homebrew"
        folder.mkdir()
        (folder / "neogeo.xml").write_text(software_list(), encoding="utf-8")
        (folder / "05_scrolling.zip").touch()
        profile = app.cartridge_profile(find_cartridges(self.roms, FAMILIES)["05_scrolling"], FAMILIES)
        self.assertEqual(profile["graphics"], "neogeo")
        self.assertEqual((profile["setname"], profile["title"]), ("05_scrolling", "Parallax scrolling"))
        self.assertTrue(profile["experimental"] and profile["cartridge"])
        self.assertFalse(app.profile_has_audio(profile))
        self.assertIsNone(app.cartridge_profile(None, FAMILIES))


class CartridgeWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roms = self.root / "roms"
        self.mame = self.root / "mame"
        for path in (self.root / "project" / "sessions", self.mame, self.roms):
            path.mkdir(parents=True)
        (self.mame / "mame.exe").touch()
        (self.roms / "pacman.zip").touch()
        self.homebrew = self.roms / "ngdevkit"
        self.homebrew.mkdir()
        (self.homebrew / "neogeo.xml").write_text(software_list(), encoding="utf-8")
        (self.homebrew / "05_scrolling.zip").touch()
        (self.homebrew / "neogeo.zip").touch()     # the open source BIOS travels with the cartridge
        patches = [
            patch("pysg.app.ROOT", self.root / "project"),
            patch("pysg.app.PROFILE_DRAFTS_FILE", self.root / "drafts.json"),
            patch.object(app.MainWindow, "_save_settings"),
            patch.object(app.MainWindow, "_load_settings", lambda window: self._settings(window)),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def _settings(self, window):
        window.mame_path.setText(str(self.mame))
        window.rom_path.setText(str(self.roms))
        window.output_path.setText(str(self.root / "output"))
        window.m1_path.setText(str(self.root / "m1"))

    def test_a_cartridge_is_listed_with_the_family_profile(self):
        window = app.MainWindow()
        self.addCleanup(lambda: (window.close(), self.qt_app.processEvents()))
        items = {window.games.item(i).data(Qt.ItemDataRole.UserRole): window.games.item(i)
                 for i in range(window.games.count())}
        # the cartridge folder is not a machine set; the cartridge is a game of its own
        self.assertEqual(set(items), {"pacman", "05_scrolling"})
        self.assertEqual(items["05_scrolling"].data(app.GAME_STATUS_ROLE), "cartridge")
        self.assertIn("Parallax scrolling", items["05_scrolling"].text())
        window.games.setCurrentItem(items["05_scrolling"])
        self.assertEqual(window.game_title.text(), "Parallax scrolling")
        chips = [window.game_chips.itemAt(i).widget().text() for i in range(window.game_chips.count())
                 if window.game_chips.itemAt(i).widget() is not None]
        self.assertIn("Cartuccia", chips)
        self.assertIn("Profilo di famiglia", chips)
        self.assertFalse(window.create_profile_button.isVisibleTo(window))
        self.assertFalse(window.analyze_hardware_button.isVisibleTo(window))
        self.assertTrue(window.capture_button.isEnabled())
        self.assertFalse(window.audio_button.isEnabled())
        self.assertIn("ngdevkit", window.game_details.text())
        self.assertEqual(window._launch_args("05_scrolling"),
                         ["-Machine", "neogeo", "-Media", "cart1", "-HashPath", str(self.homebrew),
                          "-RomPath", f"{self.homebrew};{self.roms}"])
        self.assertEqual(window._launch_args("pacman"), ["-RomPath", str(self.roms)])


if __name__ == "__main__":
    unittest.main()
