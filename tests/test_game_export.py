import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import unittest
from pathlib import Path

from pysg import app, game_data
from pysg.game_export import keeps_audio_files, minimal_profile
from pysg.hardware_profiles import load_hardware_profiles

HARDWARE = load_hardware_profiles(Path(app.HARDWARE_PROFILES_FILE))


class GameExportTests(unittest.TestCase):
    def test_minimal_profiles_give_the_same_effective_profile(self):
        for setname in ("mslug", "19xx", "gigawing"):
            shared = json.loads((environment.FIXTURES / "games" / setname / "profile.json").read_text(encoding="utf-8"))
            # a profile written out in full (family values repeated, as the user's own profiles are)
            profile = {key: value for key, value in app.with_family(shared, HARDWARE).items()
                       if key != "hardware_profile"}
            minimal = minimal_profile(profile, HARDWARE)

            self.assertEqual(app.with_family(minimal, HARDWARE), app.with_family(profile, HARDWARE), setname)
            self.assertNotIn("capture_sampling", minimal)                  # the family gives it
            self.assertEqual(list(minimal)[:3], ["setname", "title", "graphics"])

    def test_tour_template_inputs_are_not_repeated(self):
        profile = {"setname": "mslug", "title": "Metal Slug", "graphics": "neogeo",
                   "auto_tour": {"level_addr": "0x10E3B7",
                                 "env": {"SG_TOUR_HOLD": ":edge:joy:JOY1|P1 Right", "SG_TOUR_STUCK_FRAMES": "15000"}}}

        minimal = minimal_profile(profile, HARDWARE)

        self.assertEqual(minimal["auto_tour"], {"level_addr": "0x10E3B7", "env": {"SG_TOUR_STUCK_FRAMES": "15000"}})

    def test_single_board_profiles_are_kept_whole(self):
        profile = {"setname": "gng", "title": "Ghosts'n Goblins", "graphics": "m4", "audio": True}
        self.assertEqual(minimal_profile(profile, HARDWARE), profile)


    def test_audio_files_are_shared_only_when_the_family_cannot_rebuild_them(self):
        gods = {"setname": "gods", "title": "Gods", "graphics": "megadrive", "audio": True}
        self.assertTrue(keeps_audio_files(gods, HARDWARE))                      # Mega Drive: no automatic setup
        self.assertFalse(keeps_audio_files({**gods, "audio": False}, HARDWARE))
        mslug = {"setname": "mslug", "title": "Metal Slug", "graphics": "neogeo", "audio": True}
        self.assertFalse(keeps_audio_files(mslug, HARDWARE))                    # rebuilt from the M1 lists


if __name__ == "__main__":
    unittest.main()
