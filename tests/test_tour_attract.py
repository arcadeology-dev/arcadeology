import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from pysg import __main__ as main


class TourAttractTests(unittest.TestCase):
    def session(self, log: str | None):
        folder = Path(self.temp.name) / f"s{len(list(Path(self.temp.name).iterdir()))}"
        folder.mkdir()
        if log is not None:
            (folder / "tour_log.txt").write_text(log, encoding="utf-8")
        return SimpleNamespace(path=folder)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_start_frame_from_the_tour_log(self):
        new = self.session("mslug tour: level byte 0x10E3B7, last level 6\nstart pressed at frame 6120\n")
        old_shmup = self.session("gigawing tour: level byte 0xFF7341, last level 7, 7200 frames after it\n")
        old_19xx = self.session("19xx tour: last level 7, 7200 frames after it, limit 300000\n")
        recorded = self.session(None)
        self.assertEqual(main.tour_start_frame(new), 6120)
        self.assertEqual(main.tour_start_frame(old_shmup), main.TOUR_DEFAULT_START)
        self.assertEqual(main.tour_start_frame(old_19xx), main.TOUR_DEFAULT_START)
        self.assertIsNone(main.tour_start_frame(recorded))

    def test_frames_before_start_become_attract(self):
        tour = self.session("19xx tour: last level 7\n")
        levels = np.full(2000, 1)
        marked = main.with_tour_attract(tour, levels)
        self.assertTrue((marked[:1299] == main.ATTRACT_LEVEL_NUMBER).all())     # frames 1-1299
        self.assertTrue((marked[1299:] == 1).all())                             # Start frame 1300 onwards
        self.assertTrue((levels == 1).all())                                    # input untouched
        self.assertIs(main.with_tour_attract(self.session(None), levels), levels)
        self.assertIsNone(main.with_tour_attract(tour, None))


if __name__ == "__main__":
    unittest.main()
