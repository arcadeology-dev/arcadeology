import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest


class StretchTests(unittest.TestCase):
    def test_stretches_only_where_sprites_become_animations(self):
        from pysg import app

        self.assertTrue(app.stretch_available({"graphics": "neogeo"}))
        self.assertFalse(app.stretch_available({"graphics": "cps2"}))
        self.assertFalse(app.stretch_available(None))

    def test_a_stretch_comes_from_its_recorded_game(self):
        from pathlib import Path

        from pysg import app

        game = Path("sessions") / "mslug2_play_20261207_205213_762238"
        self.assertEqual(app.stretch_origin(game.with_name(game.name + "_stretch_4032-5832")), game)
        self.assertEqual(app.stretch_origin(game), game)

    def test_session_frame_count_reads_the_manifest(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from pysg import app

        with TemporaryDirectory() as folder:
            session = Path(folder)
            self.assertEqual(app.session_frame_count(session), 0)
            (session / "manifest.json").write_text(json.dumps({"frames": 600}))
            self.assertEqual(app.session_frame_count(session), 600)


if __name__ == "__main__":
    unittest.main()
