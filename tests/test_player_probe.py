import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import tempfile
import unittest
from pathlib import Path

import numpy as np

from pysg import player_probe

MOVES = [("idle", 20), ("right", 30), ("idle", 10), ("left", 30), ("idle", 10), ("jump", 20), ("idle", 30),
         ("down", 10), ("idle", 10)]


def synthetic_run(folder: Path, slope: bool = False) -> None:
    """RAM of 64 words: player x at word 0x31, y at 0x32 (as in Metal Slug), a copy of x at 0x10, noise elsewhere.
    slope: walking changes y (a dune) and the jump lands 1 pixel off; the level x (word 0x08) grows past the screen
    while the screen x stays (as in Metal Slug 2), and its level y sits next to it (word 0x0A)."""
    rng = np.random.default_rng(1)
    labels, rows = [], []
    x, y = 100, 329
    jump_frame = None
    for label, count in MOVES:
        for step in range(count):
            if label == "right":
                x += 1
                y -= slope and step % 3 == 0          # uphill
            elif label == "left":
                x -= 1
            if label == "jump" and step == 0:
                jump_frame = 0
            if jump_frame is not None:
                ground = jump_ground if jump_frame else y
                jump_ground = ground
                y = ground + max(0, 20 * jump_frame - jump_frame * jump_frame)    # a parabola that lands at 20
                if slope and jump_frame == 20:
                    y += 1
                jump_frame = jump_frame + 1 if jump_frame < 20 else None
            words = rng.integers(0, 0x10000, 64)
            words[0x31], words[0x32], words[0x10] = x, y, x
            words[0x20] = len(rows) % 300           # a frame counter: grows always, not a position
            if slope:
                words[0x08], words[0x0A] = x * 5, y      # level x: right moves it past the screen width
            labels.append(label)
            rows.append(words)
    (folder / "frames.txt").write_text("".join(f"{1000 + i} {label}\n" for i, label in enumerate(labels)))
    np.array(rows, ">u2").tofile(folder / "ram.bin")


class PlayerProbeTests(unittest.TestCase):
    def test_finds_x_and_y_of_the_same_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            synthetic_run(Path(tmp))
            run = player_probe.load_run(Path(tmp), 0x100000)
        self.assertEqual([s.label for s in run.segments()], [label for label, _ in MOVES])
        xs, ys = player_probe.x_candidates(run), player_probe.y_candidates(run)
        self.assertEqual(xs[0]["address"], "0x100020")               # the first copy: same values, one entry
        self.assertEqual(xs[0]["copies"], ["0x100062"])
        self.assertNotIn("0x100040", [item["address"] for item in xs])   # the frame counter is not a position
        self.assertEqual([item["address"] for item in ys], ["0x100064"])
        x, y = player_probe.best_pair(xs, ys)
        self.assertEqual((x["address"], y["address"]), ("0x100062", "0x100064"))   # fields of one object

    def test_screen_x_preferred_and_y_on_a_slope(self):
        with tempfile.TemporaryDirectory() as tmp:
            synthetic_run(Path(tmp), slope=True)
            run = player_probe.load_run(Path(tmp), 0x100000)
        xs, ys = player_probe.x_candidates(run), player_probe.y_candidates(run)
        self.assertEqual(xs[-1]["address"], "0x100010")                    # the level x, last
        self.assertFalse(xs[-1]["screen"])
        self.assertIn("0x100064", [a for item in ys for a in [item["address"], *item["copies"]]])  # walking moves it
        x, y = player_probe.best_pair(xs, ys)
        self.assertEqual((x["address"], y["address"]), ("0x100062", "0x100064"))

    def test_moves_without_left_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "frames.txt").write_text("1 idle\n2 right\n")
            np.zeros((2, 4), ">u2").tofile(folder / "ram.bin")
            run = player_probe.load_run(folder, 0)
        with self.assertRaises(ValueError):
            player_probe.x_candidates(run)


class SecondPlayerTests(unittest.TestCase):
    PLAYER = {"moveset": "idle:240", "keys": {"right": ":IN|P1 Right"},
              "p2": {"coin": ":IN|Coin 2", "start": ":IN|2 Players Start", "players": "1,2",
                     "partner_follow": {"right": ":IN|P1 Right"}, "keys": {"right": ":IN|P2 Right"}}}
    PROBE = {"coin": ":IN|Coin 1", "start": ":IN|1 Player Start", "player": PLAYER}

    def test_player_two_inputs_on_top_of_the_family(self):
        one = player_probe.player_config(self.PLAYER, self.PROBE, 1)
        self.assertEqual((one["coin"], one["keys"]["right"]), (":IN|Coin 1", ":IN|P1 Right"))
        self.assertNotIn("p2", one)
        two = player_probe.player_config(self.PLAYER, self.PROBE, 2)
        self.assertEqual((two["coin"], two["start"], two["players"]), (":IN|Coin 2", ":IN|2 Players Start", "1,2"))
        self.assertEqual(two["keys"]["right"], ":IN|P2 Right")
        self.assertEqual(two["moveset"], "idle:240")                                  # the moves are shared
        with self.assertRaises(ValueError):
            player_probe.player_config({"moveset": "idle:240"}, self.PROBE, 2)

    def test_addresses_of_each_player(self):
        player = {"x": "0x100462", "y": "0x100464", "p2": {"x": "0x100502"}}
        self.assertEqual(player_probe.player_addresses(player, 1), {"x": "0x100462", "y": "0x100464"})
        self.assertEqual(player_probe.player_addresses(player, 2), {"x": "0x100502"})
        self.assertEqual(player_probe.player_addresses(None, 2), {})


if __name__ == "__main__":
    unittest.main()
