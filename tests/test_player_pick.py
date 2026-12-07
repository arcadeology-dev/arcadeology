import tests.environment  # noqa: F401  (Italian, fixtures)

import unittest

import numpy as np

from pysg import player_pick as pp
from pysg.animations import Item


class FakeRam:
    """Work RAM per frame index: `words[index]` -> little-endian bytes."""

    def __init__(self, words: dict[int, np.ndarray]):
        self.words = words

    def has(self, index: int) -> bool:
        return index in self.words

    def __getitem__(self, index: int) -> bytes:
        return self.words[index].astype("<u2").tobytes()


def scene(frames: int = 120, lag: int = 0):
    """A character walking back and forth and jumping (x at word 3, y counted upwards at word 4), an enemy moving the other
    way (x at word 10), noise elsewhere."""
    rng = np.random.default_rng(1)
    items_by_frame, words = [], {}
    for index in range(frames):
        x = 100 + int(60 * np.sin(index / 9))           # box left, back and forth; centre = x + 16
        feet = 180 - int(30 * abs(np.sin(index / 10)))  # box bottom on screen
        enemy = 250 - index
        items_by_frame.append((index, [Item(1 + index % 3, x, feet - 48, 32, 48, frozenset({7})),
                                       Item(9, enemy, 100, 24, 24, frozenset({4}))]))
        row = rng.integers(0, 2000, 64)
        words[index + lag] = row
    for index in range(frames):
        x = 100 + int(60 * np.sin(index / 9))
        feet = 180 - int(30 * abs(np.sin(index / 10)))
        words[index + lag][3] = x + 16 + 5              # RAM x = box centre + 5
        words[index + lag][4] = 500 - feet              # RAM y grows upwards
        words[index + lag][10] = 250 - index + 12
    return items_by_frame, FakeRam(words)


def centre(frames, index):
    item = dict(frames)[index][0]
    return item.x + item.w // 2, item.y + item.h // 2


class PickTests(unittest.TestCase):
    def test_click_on_the_character_finds_its_x_and_y_words(self):
        frames, ram = scene()
        report = pp.find_player(frames, ram, 0x100000, 60, *centre(frames, 60))
        self.assertIsNotNone(report["pair"])
        self.assertEqual(report["pair"]["x"]["address"], "0x100006")
        self.assertEqual(report["pair"]["y"]["address"], "0x100008")
        self.assertEqual(report["pair"]["y"]["sign"], -1)
        self.assertEqual(report["pair"]["x"]["offset"], 5)

    def test_ram_written_a_frame_late_is_still_found(self):
        frames, ram = scene(lag=2)
        report = pp.find_player(frames, ram, 0x100000, 60, *centre(frames, 60))
        self.assertEqual(report["pair"]["x"]["address"], "0x100006")
        self.assertEqual(report["pair"]["x"]["lag"], 2)

    def test_the_copy_written_first_wins_over_the_copy_for_drawing(self):
        def candidate(address, lag):
            return pp.Candidate(address, 1, 0, 0.5, lag, 100)

        xs = [candidate(0x101580, 0), candidate(0x101578, -2)]
        ys = [candidate(0x101584, 0), candidate(0x10157C, -2), candidate(0x101568, -2)]
        x, y = pp.best_pair(xs, ys)
        self.assertEqual((x.address, y.address), (0x101578, 0x10157C))

    def test_a_click_on_nothing_says_so(self):
        frames, ram = scene()
        report = pp.find_player(frames, ram, 0x100000, 60, 5, 5)
        self.assertIsNone(report["pair"])
        self.assertEqual(report["error"], "nothing_there")

    def test_the_smallest_box_under_the_click_wins(self):
        small = Item(1, 10, 10, 10, 10, frozenset({1}))
        large = Item(2, 0, 0, 100, 100, frozenset({2}))
        self.assertIs(pp.item_at([large, small], 15, 15), small)


class AppHelperTests(unittest.TestCase):
    def test_stretch_ram_from_the_family_work_ram(self):
        from pysg import app

        families = [{"id": "snk_neogeo", "app_profile": {"graphics": "neogeo"},
                     "probe": {"work_ram": "0x100000-0x10FFFF"}}]
        profile = {"graphics": "neogeo", "hardware_profile": "snk_neogeo"}
        self.assertEqual(app.stretch_ram(profile, families), ":maincpu:100000-10FFFF")
        self.assertIsNone(app.stretch_ram({"graphics": "cps2"}, families))

    def test_a_stretch_comes_from_its_recorded_game(self):
        from pathlib import Path

        from pysg import app

        game = Path("sessions") / "mslug2_play_20261207_205213_762238"
        self.assertEqual(app.stretch_origin(game.with_name(game.name + "_stretch_4032-5832")), game)
        self.assertEqual(app.stretch_origin(game), game)

    def test_session_has_ram_reads_the_manifest(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from pysg import app

        with TemporaryDirectory() as folder:
            session = Path(folder)
            self.assertFalse(app.session_has_ram(session))
            (session / "manifest.json").write_text(json.dumps({"frames": 600, "frame_items": [{"tag": "workram"}]}))
            self.assertTrue(app.session_has_ram(session))
            self.assertEqual(app.session_frame_count(session), 600)


if __name__ == "__main__":
    unittest.main()
