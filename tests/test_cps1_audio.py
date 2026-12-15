import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path

from pysg.cps1_audio import SCAN_CODES, m1_game, setup_cps1_audio

M1_XML = """<m1>
  <game name="ffight" board="Capcom CPS-1"><m1data default="1" stop="247" min="1" max="255"/></game>
  <game name="dino" board="Capcom QSound (CPS version)"><m1data default="1" stop="65280" min="1" max="255"/></game>
  <game name="nostop" board="Capcom CPS-1"><m1data default="1" stop="-1" min="1" max="255"/></game>
</m1>
"""


def _bridge(root: Path, lists: dict[str, str]) -> Path:
    bridge = root / "BridgeM1"
    (bridge / "lists" / "en").mkdir(parents=True)
    (bridge / "m1.xml").write_text(M1_XML, encoding="utf-8")
    for name, text in lists.items():
        (bridge / "lists" / "en" / f"{name}.lst").write_text(text, encoding="utf-8")
    return bridge


class Cps1AudioSetupTests(unittest.TestCase):
    def test_m1_game_gives_board_and_stop(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            xml = _bridge(Path(temp_dir), {}) / "m1.xml"

            self.assertEqual(m1_game(xml, ["ffight"]), ("ffight", "Capcom CPS-1", 0xF7))
            self.assertEqual(m1_game(xml, ["ffightu", "ffight"]), ("ffight", "Capcom CPS-1", 0xF7))
            self.assertEqual(m1_game(xml, ["nostop"])[2], None)
            self.assertIsNone(m1_game(xml, ["missing"]))

    def test_latch_config_lists_m1_tracks_and_scans_the_other_codes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {"ffight": "#082 Demo BGM\n#149 Phone 1\n"})
            game_dir = root / "local" / "ffight"

            result = setup_cps1_audio("ffight", bridge, game_dir)

            config = json.loads((game_dir / "sound.json").read_text(encoding="utf-8"))
            self.assertEqual(config["cmd"], "0x800181")
            self.assertEqual(config["idle"], "0xFF")
            self.assertEqual(config["stop"], "0xF7")
            self.assertEqual(config["learn_stop"], "1")
            self.assertFalse(result["qsound"])
            lines = (game_dir / "tracks.txt").read_text(encoding="ascii").splitlines()
            self.assertEqual(lines[:2], ["82|music_082_Demo_BGM.wav|330", "149|music_149_Phone_1.wav|330"])
            self.assertEqual(result["scanned"], len(SCAN_CODES) - 2)
            self.assertIn("1|sfx_001.wav|8", lines)
            self.assertNotIn("82|sfx_082.wav|8", lines)
            self.assertFalse(any(line.startswith("240|") for line in lines))

    def test_no_scan_keeps_only_the_m1_list(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {"nostop": "#001 Theme\n"})
            game_dir = root / "local" / "nostop"

            result = setup_cps1_audio("nostop", bridge, game_dir, scan=False)

            config = json.loads((game_dir / "sound.json").read_text(encoding="utf-8"))
            self.assertEqual(config["stop"], "0xF7")   # family default when m1.xml has none
            self.assertEqual(result["scanned"], 0)
            self.assertEqual(len((game_dir / "tracks.txt").read_text(encoding="ascii").splitlines()), 1)

    def test_qsound_board_gets_the_cps2_protocol_without_scan(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {"dino": "#001 Theme\n"})
            game_dir = root / "local" / "dino"

            result = setup_cps1_audio("dino", bridge, game_dir)

            config = json.loads((game_dir / "sound.json").read_text(encoding="utf-8"))
            self.assertTrue(result["qsound"])
            self.assertEqual(config["protocol"], "qsound")
            self.assertEqual(config["qs_wait"], "0xF1801E")
            self.assertEqual(config["stop"], "0xFF00")
            self.assertEqual(result["scanned"], 0)

    def test_hand_written_config_wins(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bridge = _bridge(root, {})
            game_dir = root / "local" / "manual"
            game_dir.mkdir(parents=True)
            (game_dir / "sound.ps1").write_text("$SoundCfg = @{}", encoding="utf-8")

            self.assertEqual(setup_cps1_audio("manual", bridge, game_dir)["status"], "manual")
            self.assertFalse((game_dir / "sound.json").exists())


if __name__ == "__main__":
    unittest.main()
