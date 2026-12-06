import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import tempfile
import unittest
from pathlib import Path

import numpy as np

from pysg import player_probe

MOVES = [("idle", 20), ("right", 30), ("idle", 10), ("left", 30), ("idle", 10), ("jump", 20), ("idle", 30),
         ("down", 10), ("idle", 10)]


def synthetic_run(folder: Path) -> None:
    """RAM of 64 words: player x at word 0x31, y at 0x32 (as in Metal Slug), a copy of x at 0x10, noise elsewhere."""
    rng = np.random.default_rng(1)
    labels, rows = [], []
    x, y = 100, 329
    jump_frame = None
    for label, count in MOVES:
        for step in range(count):
            if label == "right":
                x += 1
            elif label == "left":
                x -= 1
            if label == "jump" and step == 0:
                jump_frame = 0
            if jump_frame is not None:
                y = 329 + max(0, 20 * jump_frame - jump_frame * jump_frame)    # a parabola that lands at 20
                jump_frame = jump_frame + 1 if jump_frame < 20 else None
            words = rng.integers(0, 0x10000, 64)
            words[0x31], words[0x32], words[0x10] = x, y, x
            words[0x20] = len(rows) % 300           # a frame counter: grows always, not a position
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

    def test_moves_without_left_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "frames.txt").write_text("1 idle\n2 right\n")
            np.zeros((2, 4), ">u2").tofile(folder / "ram.bin")
            run = player_probe.load_run(folder, 0)
        with self.assertRaises(ValueError):
            player_probe.x_candidates(run)


if __name__ == "__main__":
    unittest.main()
