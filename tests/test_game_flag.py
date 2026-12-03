import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import unittest

import numpy as np

from pysg import game_flag


def make_run(coin_at=3000, start_at=3120, idle=False, end=9000, every=60):
    frames = np.arange(every, end + 1, every)
    ram = np.zeros((frames.size, 8), np.uint8)
    playing = frames >= start_at
    ram[:, 0] = np.where(playing, 2, 1)                      # the flag: 1 in attract, 2 in game
    ram[:, 1] = np.where(playing, 5, 0)                      # game-only RAM: 0 in attract (ranked last)
    ram[:, 2] = (frames // every) % 200                      # score / timer: always changing
    ram[:, 3] = np.where(frames >= 1500, 3, 0)               # lives set by the demo too: same value in game
    ram[:, 4] = np.where(playing, 7, 4)                      # another state byte, different run to run (see below)
    if idle:                                                 # game over: back to attract at the end
        back = frames > end - game_flag.RETURN_WINDOW - 600
        ram[back, 0] = 1
        ram[back, 4] = 4
        ram[back, 1] = 5                                     # stale game RAM keeps its value
    return game_flag.ProbeRun(frames, ram, coin_at, start_at, idle)


class GameFlagTests(unittest.TestCase):
    def test_flag_found_and_noise_dropped(self):
        candidates = game_flag.run_candidates(make_run())
        self.assertIn(0, candidates)
        self.assertEqual(candidates[0], (frozenset({1}), frozenset({2})))
        self.assertNotIn(2, candidates)                      # changes all the time
        self.assertNotIn(3, candidates)                      # the demo sets it as well

    def test_idle_probe_drops_stale_game_ram(self):
        candidates = game_flag.run_candidates(make_run(idle=True))
        self.assertIn(0, candidates)
        self.assertNotIn(1, candidates)                      # still 5 after the game over

    def test_runs_must_agree_and_zero_attract_bytes_rank_last(self):
        first = make_run(coin_at=3000, start_at=3120)
        second = make_run(coin_at=4800, start_at=4920)
        second.ram[second.frames >= second.start_at, 4] = 8  # different game value in the second run
        ranked = game_flag.combine([first, second], base=0xFF0000)
        addresses = [item["address"] for item in ranked]
        self.assertEqual(addresses, ["0xFF0000", "0xFF0001"])
        self.assertEqual(ranked[0]["game_values"], [2])

    def test_parse_range(self):
        self.assertEqual(game_flag.parse_range("0xFF0000-0xFFFFFF"), (0xFF0000, 0xFFFFFF))
        with self.assertRaises(ValueError):
            game_flag.parse_range("0x10-0x12")


if __name__ == "__main__":
    unittest.main()
