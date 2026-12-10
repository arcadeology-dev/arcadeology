import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest


class StretchTests(unittest.TestCase):
    def test_stretches_only_where_sprites_become_animations(self):
        from pysg import app

        self.assertTrue(app.stretch_available({"graphics": "neogeo"}))
        self.assertTrue(app.stretch_available({"graphics": "cps2"}))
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

    def test_a_tour_is_played_again_with_its_choice_and_players(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest import mock

        from pysg import app

        profile = {"setname": "mslug", "auto_tour": {"level_addr": "0x10E3B7"},
                   "auto_cheats": {"planes": ["Pistola", "Mitragliatrice pesante"]}}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            new = root / "mslug_tour_2p_mitragliatricepesante_20261207_101010"
            new.mkdir()
            (new / app.TOUR_SETTINGS_FILE).write_text(json.dumps({"choice": 1, "players": 2}))
            self.assertEqual(app.tour_settings(new, profile), {"choice": 1, "players": 2})
            # older tours: the choice from the name, in the user's profile names
            old = root / "mslug_tour_pistola_20261202_211925"
            old.mkdir()
            self.assertEqual(app.tour_settings(old, profile), {"choice": 0, "players": 1})
            # or in the community profile's (English) names; players from the tour log
            renamed = root / "mslug_tour_2p_heavymachinegun"
            renamed.mkdir()
            (renamed / "tour_log.txt").write_text("mslug tour: level byte 0x10E3B7, players 1,2\n")
            community = root / "games" / "mslug"
            community.mkdir(parents=True)
            (community / "profile.json").write_text(json.dumps(
                {"auto_cheats": {"planes": ["Pistol", "Heavy Machine Gun"]}}))
            with mock.patch.object(app.game_data, "ROOT", root):
                self.assertEqual(app.tour_settings(renamed, profile), {"choice": 1, "players": 2})
            self.assertIsNone(app.tour_settings(root / "mslug_tour_unknownweapon", profile))
            self.assertIsNone(app.tour_settings(root / "mslug_play_20261202_185932_821697", profile))
            self.assertIsNone(app.tour_settings(new, {"graphics": "neogeo"}))

    def test_a_demo_notes_whether_it_started_from_an_empty_nvram(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from pysg import app

        with TemporaryDirectory() as folder:
            demo = Path(folder) / "ddtod_capture_20261210_101010"
            demo.mkdir()
            self.assertFalse(app.demo_clean_nvram(demo))          # demos captured before -CleanNvram
            # written by PowerShell's Out-File -Encoding utf8: with a byte order mark
            (demo / app.CAPTURE_SETTINGS_FILE).write_text('{"clean_nvram": true}', encoding="utf-8-sig")
            self.assertTrue(app.demo_clean_nvram(demo))

    def test_a_tour_played_again_is_compared_on_the_saved_video_ram(self):
        from pathlib import Path
        from unittest import mock

        import numpy as np

        from pysg import animation_studio, session as session_module

        class Frames(list):
            def has(self, index):
                return self[index] is not None

        def fake(frames):
            loaded = mock.Mock()
            loaded.has_share.return_value = False
            loaded.has_item.return_value = True
            loaded.item_frames.return_value = Frames(frames)
            return loaded

        def fake_cps2(bank1, bank2):
            loaded = mock.Mock()
            loaded.has_share.return_value = True
            loaded.share_frames.side_effect = lambda tag: Frames(bank1 if tag == ":objram1" else bank2)
            return loaded

        same, other = np.zeros(4, dtype=np.uint8), np.ones(4, dtype=np.uint8)
        original = fake([same, None, same, None, same, same])
        copy = fake([None, None, other, same, same, same])

        def compare(first, second):
            with mock.patch.object(session_module.Session, "load", side_effect=[first, second]),                     mock.patch.object(session_module, "share_has_frame", lambda share, i: share[i] is not None):
                return animation_studio.replay_differences(Path("a"), Path("b"))

        self.assertEqual(compare(original, copy), (3, [2], 5))
        # CPS-2: both object RAM banks compared
        self.assertEqual(compare(fake_cps2([same, same, same], [same, same, same]),
                                 fake_cps2([same, same, same], [same, other, same])), (3, [1], 2))

    def test_same_game_when_the_frames_match_up_to_the_end(self):
        from pysg.animation_studio import same_game

        self.assertTrue(same_game(100, [], 500))
        self.assertTrue(same_game(100, [3], 500))           # a transient difference on the first frame
        self.assertFalse(same_game(100, [480, 500], 500))   # diverged: still different at the end
        self.assertFalse(same_game(100, list(range(0, 60, 5)), 500))   # too many differences

    def test_the_timeline_keeps_a_valid_stretch(self):
        from PySide6.QtWidgets import QApplication

        from pysg.stretch_view import RangeSlider

        QApplication.instance() or QApplication([])
        timeline = RangeSlider()
        timeline.setRange(1, 1000)
        moves = []
        timeline.rangeChanged.connect(lambda first, last: moves.append((first, last)))
        timeline.setValues(100, 400, emit=True)
        self.assertEqual(timeline.values(), (100, 400))
        timeline.setValues(500, 300, emit=True)          # the last frame always after the first
        self.assertEqual(timeline.values(), (500, 501))
        timeline.setValues(-50, 5000)                     # clamped to the game
        self.assertEqual(timeline.values(), (1, 1000))
        self.assertEqual(moves, [(100, 400), (500, 501)])

    def test_timecodes_follow_the_real_refresh_rate(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from pysg.stretch_view import session_refresh, timecode, timecode_frame

        self.assertEqual(timecode(1, 60), "00:00:00")
        self.assertEqual(timecode(72590, 60), "20:09:49")
        self.assertEqual(timecode(72590, 59.185606), "20:26:27")      # a Neo Geo second is a little longer
        for rate in (60, 59.185606):
            self.assertTrue(all(timecode_frame(timecode(frame, rate), rate) == frame for frame in range(1, 20000)))
        self.assertEqual(timecode_frame("1:00", 60), 61)                # seconds and frames only
        self.assertIsNone(timecode_frame("00:75:00", 60))
        self.assertIsNone(timecode_frame("frame 12", 60))
        with TemporaryDirectory() as folder:
            session = Path(folder)
            (session / "manifest.json").write_text(json.dumps({"family": "neogeo", "screen": {"width": 320}}))
            self.assertAlmostEqual(session_refresh(session), 59.185606)  # captured before "refresh"
            (session / "manifest.json").write_text(json.dumps({"screen": {"refresh": 57.5}}))
            self.assertEqual(session_refresh(session), 57.5)

if __name__ == "__main__":
    unittest.main()


class StretchEstimateTests(unittest.TestCase):
    def test_wait_and_memory_limit_of_a_stretch(self):
        from pysg import stretch_view as sv

        capture, analysis = sv.stretch_seconds("cps2", 4000, 24000, 60.0)
        self.assertTrue(180 <= capture <= 240)                # measured 208 s
        self.assertTrue(110 <= analysis <= 160)               # measured 132 s
        self.assertTrue(25 <= sum(sv.stretch_seconds("cps2", 14000, 15200, 60.0)) - 70 <= 45)   # 70 s + 39 s
        self.assertIsNone(sv.max_stretch_frames(None))
        self.assertEqual(sv.max_stretch_frames(1_000_000_000), 0)
        self.assertGreater(sv.max_stretch_frames(1_650_000_000), 20_000)   # the 20,001-frame test ran with this free
        self.assertEqual(sv.max_stretch_frames(3_100_000_000), 2_000_000_000 // sv.ANALYSIS_BYTES_PER_FRAME)
        self.assertEqual(sv.duration_text(45), "45 s")
        self.assertEqual(sv.duration_text(750), "12 min 30 s")
        self.assertEqual(sv.duration_text(3900), "1 h 05 min")

    def test_the_dialog_refuses_a_stretch_too_long_for_the_memory(self):
        import json
        import tempfile
        from pathlib import Path

        from PySide6.QtWidgets import QApplication

        from pysg.stretch_view import StretchDialog

        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder)
            (session / "manifest.json").write_text(json.dumps({"family": "cps2", "screen": {"refresh": 60.0}}))
            (session / "frames.jsonl").write_text("")
            dialog = StretchDialog(session, 100_000, 100_000, available_memory=4_000_000_000)
            self.assertEqual(dialog.stretch(), (100_000 - 3600, 100_000))   # one minute at the end
            self.assertTrue(dialog.ok_button.isEnabled())
            dialog.first.setValue(1)                                         # the whole game: fits now
            self.assertTrue(dialog.ok_button.isEnabled())
            dialog = StretchDialog(session, 100_000, 100_000, available_memory=1_500_000_000)
            dialog.first.setValue(1)                                         # too little memory free
            self.assertFalse(dialog.ok_button.isEnabled())

    def test_a_cancelled_job_removes_only_what_is_inside_its_folder(self):
        import tempfile
        from pathlib import Path

        from pysg.app import remove_partial

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "sessions"
            partial = root / "game_stretch_1-100"
            partial.mkdir(parents=True)
            (partial / "share.bin").write_bytes(b"x")
            outside = Path(folder) / "keep"
            outside.mkdir()
            self.assertFalse(remove_partial(root, outside))
            self.assertFalse(remove_partial(root, root))
            self.assertTrue(remove_partial(root, partial))
            self.assertFalse(partial.exists())
            self.assertTrue(outside.exists() and root.exists())
