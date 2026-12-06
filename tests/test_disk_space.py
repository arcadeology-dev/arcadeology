import tests.environment  # noqa: F401  (Italian, fixtures)

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pysg import disk_space as ds


class EstimateTests(unittest.TestCase):
    def test_neogeo_tour_close_to_a_real_session(self):
        # Metal Slug tour: 93,997 frames, VRAM every 5 frames -> 1.38 GB
        size = ds.capture_bytes({"graphics": "neogeo", "capture_sampling": {"share_every": 5}}, 93_997)
        self.assertAlmostEqual(size / 1e9, 1.38, delta=0.2)

    def test_dense_capture_overrides_the_profile_sampling(self):
        profile = {"graphics": "neogeo", "capture_sampling": {"share_every": 5}}
        self.assertGreater(ds.capture_bytes(profile, 1000, share_every=1), 4 * ds.capture_bytes(profile, 1000))

    def test_cps2_tour_close_to_a_real_session(self):
        # 19xx tour: 149,588 frames, object RAM every 5, :gfxram every 60 -> 1.12 GB
        profile = {"graphics": "cps2", "capture_sampling": {"every": 60, "share_every": 5}}
        self.assertAlmostEqual(ds.capture_bytes(profile, 149_588) / 1e9, 1.12, delta=0.2)

    def test_moves_and_tracks(self):
        self.assertEqual(ds.moves_frames("idle:240,right+jump!:90,fire*:40"), 370)
        with TemporaryDirectory() as folder:
            tracks = Path(folder) / "tracks.txt"
            tracks.write_text("2|music_002_A.wav|30\n# comment\n224|sfx_224_B.wav|5\n", encoding="utf-8")
            self.assertEqual(ds.track_seconds(tracks), 35)
        self.assertEqual(ds.audio_bytes(10), int(10 * ds.AUDIO_BYTES_PER_SECOND * 1.5))


class ShortageTests(unittest.TestCase):
    def test_enough_space(self):
        self.assertIsNone(ds.shortage(Path("."), 1 * ds.GIB, free=4 * ds.GIB))

    def test_the_reserve_must_stay_free(self):
        message = ds.shortage(Path("."), 1 * ds.GIB, free=int(2.5 * ds.GIB))
        self.assertIsNotNone(message)
        self.assertIn("2.5 GB", message)

    def test_free_bytes_of_a_missing_folder_uses_its_parent(self):
        with TemporaryDirectory() as folder:
            self.assertGreater(ds.free_bytes(Path(folder) / "not" / "yet"), 0)


class WatchTests(unittest.TestCase):
    def test_stops_once_below_the_minimum(self):
        calls = []
        levels = iter([10 * ds.GIB, 10 * ds.GIB, ds.GIB])

        def free(_path):
            return next(levels, ds.GIB)

        with ds.DiskWatch(Path("."), lambda: calls.append(1), interval=0.01, free=free) as watch:
            deadline = time.monotonic() + 2
            while not watch.triggered and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertTrue(watch.triggered)
        self.assertEqual(calls, [1])

    def test_no_stop_with_enough_space(self):
        with ds.DiskWatch(Path("."), lambda: self.fail("stopped"), interval=0.01,
                          free=lambda _path: 10 * ds.GIB) as watch:
            time.sleep(0.05)
        self.assertFalse(watch.triggered)

    def test_request_stop_writes_the_file_the_plugin_looks_for(self):
        with TemporaryDirectory() as folder:
            session = Path(folder) / "session"
            ds.request_stop(session)
            self.assertTrue((session / ds.STOP_REQUEST).is_file())


if __name__ == "__main__":
    unittest.main()
