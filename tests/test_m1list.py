import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path

from pysg.m1list import convert


class M1ListTests(unittest.TestCase):
    def test_voice_commands_are_not_treated_as_music(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "tracks.lst"
            target = Path(temp_dir) / "tracks.txt"
            source.write_text("#064 Attract Mode <time=\"20\">\n#211 [Voice] 88 Games\n#001 [SFX] Coin\n",
                              encoding="utf-8")

            convert(str(source), str(target), music_max=45, sfx_max=5)

            self.assertEqual(target.read_text(encoding="ascii").splitlines(), [
                "64|music_064_Attract_Mode.wav|22",
                "211|voice_211_88_Games.wav|5",
                "1|sfx_001_Coin.wav|5",
            ])


    def test_hexadecimal_codes_and_header_lines(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "tracks.lst"
            target = Path(temp_dir) / "tracks.txt"
            source.write_text(
                "$name=19xx\n$version=2\n$default=030\n$fixed_volume=122\n$main\n"
                "#030 QSound Logo\n#529 19-XX\n$213 1942 BGM remixed\n#030 duplicate\n",
                encoding="utf-8",
            )

            convert(str(source), str(target), music_max=150, sfx_max=8)

            self.assertEqual(target.read_text(encoding="ascii").splitlines(), [
                "30|music_030_QSound_Logo.wav|150",
                "529|music_529_19_XX.wav|150",
                "531|music_531_1942_BGM_remixed.wav|150",
            ])


if __name__ == "__main__":
    unittest.main()
