import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from pysg import app
from pysg.hardware_profiles import load_hardware_profiles
from pysg.m1list import convert
from pysg.neogeo_audio import setup_neogeo_audio
from pysg.sfx_groups import group_effects

HARDWARE = load_hardware_profiles(Path(app.HARDWARE_PROFILES_FILE))


def write_wav(path: Path, samples: np.ndarray, rate: int = 48000) -> None:
    data = np.clip(samples, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(data.tobytes())


class FamilyProfileTests(unittest.TestCase):
    def test_game_fields_go_on_top_of_the_family(self):
        game = {"setname": "mslug2", "title": "Metal Slug 2", "graphics": "neogeo",
                "graphics_options": {"level_read": "level"},
                "auto_tour": {"level_addr": "0x10E3B7", "env": {"SG_TOUR_PROGRESS_ADDR": "0x106E98"}}}

        profile = app.with_family(game, HARDWARE)

        self.assertEqual(profile["hardware_profile"], "snk_neogeo")
        self.assertEqual(profile["audio_auto"], "neogeo_latch")
        self.assertEqual(profile["capture_sampling"], {"share_every": 5, "share_phase": 4})
        self.assertEqual(profile["graphics_options"], {"scale": 2, "validate": True, "level_read": "level"})
        env = profile["auto_tour"]["env"]
        self.assertEqual(env["SG_TOUR_HOLD"], ":edge:joy:JOY1|P1 Right")           # run-and-gun template
        self.assertEqual(env["SG_TOUR_PROGRESS_ADDR"], "0x106E98")                 # the game's own address
        self.assertTrue(app.tour_available(profile))

    def test_game_can_pick_another_template_and_override_inputs(self):
        game = {"setname": "x", "graphics": "neogeo",
                "auto_tour": {"level_addr": "0x1", "template": "shmup", "env": {"SG_TOUR_FIRE": ":edge:joy:JOY1|P1 B"}}}

        env = app.with_family(game, HARDWARE)["auto_tour"]["env"]

        self.assertNotIn("SG_TOUR_HOLD", env)
        self.assertEqual(env["SG_TOUR_FIRE"], ":edge:joy:JOY1|P1 B")
        with self.assertRaisesRegex(ValueError, "modello di giro"):
            app.with_family({"graphics": "neogeo", "auto_tour": {"template": "missing"}}, HARDWARE)

    def test_family_draft_has_tour_inputs_but_no_tour_without_a_level_address(self):
        draft = {"title": "Shock Troopers", "rom_status": "verified",
                 "hardware_analysis": {"status": "completed", "candidates": [{"id": "snk_neogeo"}]}}

        profile = app.experimental_family_profile("shocktro", draft, HARDWARE)

        self.assertIn("SG_TOUR_START", profile["auto_tour"]["env"])
        self.assertFalse(app.tour_available(profile))
        self.assertTrue(app.profile_has_audio(profile))                           # automatic Neo Geo audio

    def test_single_board_games_have_no_family(self):
        profile = {"setname": "gng", "graphics": "m4"}
        self.assertIs(app.with_family(profile, HARDWARE), profile)


class NeoGeoAudioTests(unittest.TestCase):
    def test_setup_lists_music_and_scans_the_other_codes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            lists = root / "BridgeM1" / "lists" / "en"
            lists.mkdir(parents=True)
            (lists / "mslug.lst").write_text(
                '$main\n#002 Neo Geo Logo\n#030 [Command] Bank Switcher (sfx)  <time="1">\n'
                '#224 [Voice] "Metal Slug" <time="2">\n#033 Main Theme\n', encoding="utf-8")
            game_dir = root / "local" / "mslug"

            result = setup_neogeo_audio("mslug", root / "BridgeM1", game_dir)

            config = json.loads((game_dir / "sound.json").read_text(encoding="utf-8"))
            self.assertEqual((config["cmd"], config["stop"], config["kick"]), ("0x320000", "0x03", "0x300001"))
            lines = (game_dir / "tracks.txt").read_text(encoding="ascii").splitlines()
            self.assertEqual(lines[:3], ["2|music_002_Neo_Geo_Logo.wav|330", '224|voice_224_Metal_Slug.wav|4',
                                         "33|music_033_Main_Theme.wav|330"])
            codes = [int(line.split("|")[0]) for line in lines]
            self.assertNotIn(30, codes[:3])                                         # the command is not a track
            self.assertEqual(result["scanned"], 252 - 2)                            # 4-255 minus 33 and 224
            self.assertIn("4|sfx_004.wav|8", lines)
            self.assertNotIn(3, codes)

    def test_hand_written_config_wins(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            game_dir = Path(temp_dir) / "local" / "mslug"
            game_dir.mkdir(parents=True)
            (game_dir / "sound.ps1").write_text("$SoundCfg = @{}", encoding="utf-8")
            self.assertEqual(setup_neogeo_audio("mslug", Path(temp_dir), game_dir)["status"], "manual")

    def test_m1_command_entries_are_skipped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source, target = Path(temp_dir) / "a.lst", Path(temp_dir) / "a.txt"
            source.write_text("#000 [Command] Bank Switcher (Music)\n#043 The Military System\n", encoding="utf-8")
            self.assertEqual(convert(str(source), str(target)), ["43|music_043_The_Military_System.wav|150"])


class SfxGroupTests(unittest.TestCase):
    def test_grouping_drops_silent_moves_duplicates_and_renames(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            audio = Path(temp_dir) / "audio"
            audio.mkdir()
            rate = 48000
            t = np.arange(rate * 4) / rate
            beep = 8000 * np.sin(2 * np.pi * 440 * t) * np.exp(-t)                 # 4 s tonal, decaying
            rng = np.random.default_rng(1)
            blast = 8000 * rng.standard_normal(rate // 2)                            # 0.5 s noise
            write_wav(audio / "sfx_010.wav", beep)
            write_wav(audio / "sfx_015.wav", beep)                                   # same sound, another code
            write_wav(audio / "sfx_020.wav", blast)
            write_wav(audio / "music_033_Theme.wav", beep)
            report = {"tracks": {
                "sfx_010.wav": {"type": "sfx", "duration_s": 4.0},
                "sfx_015.wav": {"type": "sfx", "duration_s": 4.0},
                "sfx_020.wav": {"type": "sfx", "duration_s": 0.5},
                "sfx_025.wav": {"status": "silent (skipped)"},
                "music_033_Theme.wav": {"type": "ends", "duration_s": 4.0},
            }}
            (audio / "audio_report.json").write_text(json.dumps(report), encoding="utf-8")
            tracks = Path(temp_dir) / "tracks.txt"
            tracks.write_text("33|music_033_Theme.wav|330\n10|sfx_010.wav|8\n15|sfx_015.wav|8\n"
                              "20|sfx_020.wav|8\n25|sfx_025.wav|8\n", encoding="ascii")
            self.assertTrue(app.has_scanned_effects(tracks))

            result = group_effects(audio, tracks, log=lambda _line: None)

            self.assertEqual((result["sounding"], result["unique"]), (3, 2))
            names = sorted(path.name for path in audio.glob("*.wav"))
            self.assertEqual(names, ["music_033_Theme.wav", "sfx_1_short_020.wav", "sfx_3_long_tonal_010_x2.wav"])
            self.assertTrue((audio / "duplicati" / "sfx_015.wav").is_file())
            self.assertEqual(tracks.read_text(encoding="ascii").splitlines(), [
                "33|music_033_Theme.wav|330", "20|sfx_1_short_020.wav|8", "10|sfx_3_long_tonal_010_x2.wav|8"])
            saved = json.loads((audio / "audio_report.json").read_text(encoding="utf-8"))["tracks"]
            self.assertEqual(saved["sfx_3_long_tonal_010_x2.wav"]["same_as_codes"], [15])
            self.assertFalse(app.has_scanned_effects(tracks))
            self.assertEqual(group_effects(audio, tracks)["status"], "nothing to group")


if __name__ == "__main__":
    unittest.main()
