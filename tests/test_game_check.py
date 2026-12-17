import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path

from pysg import app
from pysg.game_check import check_game_folder
from pysg.hardware_profiles import load_hardware_profiles

HARDWARE = load_hardware_profiles(Path(app.HARDWARE_PROFILES_FILE))
ROOT = Path(app.ROOT)


class GameCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def folder(self, layer: str, setname: str, files: dict[str, str]) -> Path:
        path = Path(self.temp.name) / layer / setname
        path.mkdir(parents=True)
        for name, text in files.items():
            (path / name).write_text(text, encoding="utf-8")
        return path

    def errors(self, folder: Path, community=None) -> list[str]:
        return [f.message for f in check_game_folder(folder, community, HARDWARE) if f.level == "error"]

    def test_template_and_shareable_profiles_are_valid(self):
        self.assertEqual(self.errors(ROOT / "games" / "_template"), [])
        for setname in ("mslug", "19xx", "gigawing"):
            folder = environment.FIXTURES / "games" / setname
            self.assertEqual(self.errors(folder, community=True), [], setname)

    def test_code_files_are_refused_in_shared_profiles(self):
        profile = json.dumps({"setname": "mslug2", "title": "Metal Slug 2", "graphics": "neogeo"})
        folder = self.folder("games", "mslug2", {"profile.json": profile, "cheats.lua": "-- code", "tool.ps1": ""})

        errors = self.errors(folder)

        self.assertEqual(len(errors), 2)
        self.assertIn("convertire cheats.lua in cheats.txt", errors[0])
        # the user's own folder may keep its hand-written cheats.lua (not shareable)
        own = self.folder("local", "mslug2", {"profile.json": profile, "cheats.lua": "-- code"})
        self.assertEqual(self.errors(own), [])
        self.assertTrue(self.errors(own, community=True))

    def test_local_folder_with_additions_only(self):
        fixes = '{"version": 1, "fixes": []}'
        # the profile of gigawing is in games/: the local folder holds only the corrections
        self.assertEqual(check_game_folder(self.folder("local", "gigawing", {"sprite_fixes.json": fixes}), None, HARDWARE), [])
        # a draft has no profile anywhere
        findings = check_game_folder(self.folder("local", "nogame", {"sprite_fixes.json": fixes}), None, HARDWARE)
        self.assertEqual([finding.level for finding in findings], ["warning"])
        self.assertTrue(self.errors(self.folder("games", "nogame", {"notes.md": ""})))

    def test_profile_and_data_mistakes_are_reported(self):
        profile = {"setname": "other", "title": "", "graphics": "neogeo",
                   "auto_cheats": {"levels": 0, "planes": ["A"]},
                   "auto_tour": {"last_level": 3, "default_choice": 5, "env": {"SG_OUT": "x"}},
                   "graphics_options": {"level_read": "level"}}
        cheats = "write 0x100377\nboom 1 2\nwrite 0x100485 0x1FF\nlevel 0x10E3B7\n"
        tracks = "33|music_033_Theme.wav|330\n34|Theme.wav|330\nx|sfx_1.wav|8\n"
        folder = self.folder("games", "game", {"profile.json": json.dumps(profile), "cheats.txt": cheats,
                                               "tracks.txt": tracks})

        errors = "\n".join(self.errors(folder))

        for expected in ("setname 'other'", "manca il titolo", "auto_cheats.levels", "auto_tour senza level_addr",
                         "default_choice", "SG_OUT", "level_read", "riga 1: write richiede 2 valori",
                         "direttiva sconosciuta 'boom'", "valore non valido '0x1FF'", "nome 'Theme.wav'",
                         "codice non valido 'x'"):
            self.assertIn(expected, errors)

    def test_addresses_outside_the_family_work_ram_are_warned(self):
        profile = {"setname": "game", "title": "Game", "graphics": "neogeo", "level_addr": "0xFF4DD4"}
        folder = self.folder("games", "game", {"profile.json": json.dumps(profile)})

        findings = check_game_folder(folder, None, HARDWARE)

        self.assertTrue(any("fuori dalla RAM di lavoro" in f.message and f.level == "warning" for f in findings))

    def test_mailbox_sound_config_is_known(self):
        profile = {"setname": "gods", "title": "Gods", "graphics": "megadrive", "audio": True}
        sound = {"protocol": "mailbox", "mb_cpu": ":genesis_snd_z80", "mb_music": "0x1F81", "mb_sfx": "0x1F83",
                 "mb_ready": "0x1FAD=0", "poke16": "0xA11100=0x0000", "halt": ":maincpu:scan", "stop": "10"}
        folder = self.folder("local", "gods", {"profile.json": json.dumps(profile), "sound.json": json.dumps(sound),
                                               "tracks.txt": "live:505|music_title.wav|80\n0|music_000.wav|330\n1|sfx_001.wav|8\n"})

        findings = check_game_folder(folder, None, HARDWARE)

        self.assertEqual([f.message for f in findings if "sound.json" in f.message or "tracks.txt" in f.message], [])
        # a live track (the game's own sound from a frame) is counted by the app like the others
        self.assertEqual(app.parse_soundtest_completion("traccia 1 codice live -> music_title.wav: 80,0 s registrati"),
                         (1, "music_title.wav"))

    def test_call_sound_config_is_known(self):
        profile = {"setname": "gunstar", "title": "Gunstar Heroes", "graphics": "megadrive", "audio": True}
        sound = {"protocol": "call", "call": "0x65600", "call_queue": "0xFFF80A", "call_stub": "0xFF0000",
                 "call_stack": "0xFFF000", "halt": ":maincpu:scan", "stop": "0xF9"}
        folder = self.folder("local", "gunstar", {"profile.json": json.dumps(profile), "sound.json": json.dumps(sound),
                                                  "tracks.txt": "129|music_129.wav|330\n160|sfx_160.wav|8\n"})

        findings = check_game_folder(folder, None, HARDWARE)

        self.assertEqual([f.message for f in findings if "sound.json" in f.message or "tracks.txt" in f.message], [])

if __name__ == "__main__":
    unittest.main()
