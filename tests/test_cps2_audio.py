import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path

from pysg.cps2_audio import AudioSetupError, audio_config_exists, m1_stop, setup_cps2_audio

M1_XML = """<m1>
  <game name="gigawing" board="Capcom QSound (CPS version)"><m1data default="1" stop="65280" min="1" max="255"/></game>
  <game name="other" board="x"><m1data default="1" min="1" max="255"/></game>
</m1>
"""


def _bridge(root: Path, lists: dict[str, str]) -> Path:
    bridge = root / "BridgeM1"
    (bridge / "lists" / "en").mkdir(parents=True)
    (bridge / "m1.xml").write_text(M1_XML, encoding="utf-8")
    for name, text in lists.items():
        (bridge / "lists" / "en" / f"{name}.lst").write_text(text, encoding="utf-8")
    return bridge


class Cps2AudioSetupTests(unittest.TestCase):
    def test_stop_code_comes_from_m1_xml_with_family_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bridge = _bridge(Path(temp_dir), {})

            self.assertEqual(m1_stop(bridge / "m1.xml", ["gigawing"]), ("gigawing", 0xFF00))
            self.assertEqual(m1_stop(bridge / "m1.xml", ["other"]), ("other", 0xFF00))
            self.assertIsNone(m1_stop(bridge / "m1.xml", ["missing"]))

    def test_setup_writes_family_config_and_tracks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {"gigawing": "$main\n#001 Theme of Giga Wing\n#021 Introduction\n"})
            games = root / "local" / "gigawing"

            result = setup_cps2_audio("gigawing", bridge, games)

            config = json.loads((games / "sound.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "generated")
            self.assertEqual(config["protocol"], "qsound")
            self.assertEqual(config["qs_cmd"], "0xC000")
            self.assertEqual(config["halt"], ":maincpu:scan")
            self.assertEqual(config["stop"], "0xFF00")
            self.assertEqual(
                (games / "tracks.txt").read_text(encoding="ascii").splitlines(),
                ["1|music_001_Theme_of_Giga_Wing.wav|330", "21|music_021_Introduction.wav|330"],
            )
            self.assertTrue(audio_config_exists(games))

    def test_clone_uses_the_parent_list(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {"gigawing": "#001 Theme\n"})

            setup_cps2_audio("gigawingj", bridge, root / "local" / "gigawingj", parent="gigawing")

            self.assertTrue((root / "local" / "gigawingj" / "tracks.txt").is_file())

    def test_hand_written_config_wins_and_missing_list_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {})
            games = root / "local" / "manual"
            games.mkdir(parents=True)
            (games / "sound.ps1").write_text("$SoundCfg = @{}", encoding="utf-8")

            self.assertEqual(setup_cps2_audio("manual", bridge, games)["status"], "manual")
            self.assertFalse((games / "sound.json").exists())
            with self.assertRaisesRegex(AudioSetupError, "lista brani M1"):
                setup_cps2_audio("nolist", bridge, root / "local" / "nolist")
            self.assertFalse(audio_config_exists(root / "local" / "nolist"))


if __name__ == "__main__":
    unittest.main()
