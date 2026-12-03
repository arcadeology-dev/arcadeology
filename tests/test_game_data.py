import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path

from pysg import game_data


class GameDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def profile(self, layer: str, setname: str, title: str, **extra) -> None:
        self.write(f"{layer}/{setname}/profile.json", json.dumps({"setname": setname, "title": title, **extra}))

    def test_local_profile_wins_over_the_community_one(self):
        self.profile("games", "mslug", "Metal Slug (community)", audio=False)
        self.profile("local", "mslug", "Metal Slug", audio=True)
        self.profile("games", "19xx", "19XX")
        self.profile("local", "gng", "Ghosts'n Goblins")

        profiles = game_data.load_game_profiles(self.root)

        self.assertEqual(list(profiles), ["19xx", "gng", "mslug"])          # ordered by title
        self.assertEqual(profiles["mslug"]["title"], "Metal Slug")
        self.assertTrue(profiles["mslug"]["audio"])

    def test_no_game_folders_means_no_profiles(self):
        self.assertEqual(game_data.load_game_profiles(self.root), {})

    def test_folder_name_must_match_the_setname(self):
        self.write("local/mslug/profile.json", json.dumps({"setname": "mslug2"}))
        with self.assertRaisesRegex(ValueError, "cartella"):
            game_data.load_game_profiles(self.root)

    def test_files_are_looked_up_locally_first(self):
        community = self.write("games/19xx/cheats.lua", "-- community")
        self.assertEqual(game_data.find_game_file("19xx", "cheats.lua", self.root), community)
        own = self.write("local/19xx/cheats.lua", "-- mine")
        self.assertEqual(game_data.find_game_file("19xx", "cheats.lua", self.root), own)
        self.assertIsNone(game_data.find_game_file("19xx", "tracks.txt", self.root))
        # a new file is created in local/<set>/, an existing one is used where it is
        self.assertEqual(game_data.game_file("19xx", "tracks.txt", self.root), self.root / "local" / "19xx" / "tracks.txt")
        self.assertEqual(game_data.game_file("19xx", "cheats.lua", self.root), own)


if __name__ == "__main__":
    unittest.main()
