import tests.environment  # noqa: F401  (Italian, fixtures)

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from pysg import animations as anim
from pysg.animations import Item


def item(pattern, x=10, y=10, w=32, h=32, palettes=(1,), parts=()):
    return Item(pattern, x, y, w, h, frozenset(palettes), tuple(parts))


class CycleTests(unittest.TestCase):
    def test_shortest_repeated_cycle_rotated_to_smallest_pattern(self):
        sequence = [(i, [7, 5, 6][i // 2 % 3]) for i in range(18)]          # 7 5 6 x3, 2 frames each
        cycles = anim.find_cycles(sequence)
        self.assertEqual(len(cycles), 1)
        patterns, durations, repetitions, starts = cycles[0]
        self.assertEqual(patterns, (5, 6, 7))
        self.assertEqual(durations, (2, 2, 2))
        self.assertEqual(repetitions, 3)
        self.assertEqual(starts, (2, 4, 0))

    def test_back_and_forth_cycle(self):
        poses = [1, 2, 3, 2] * 3
        cycles = anim.find_cycles([(i, pose) for i, pose in enumerate(poses)])
        self.assertEqual(cycles[0][0], (1, 2, 3, 2))

    def test_a_gap_breaks_a_run(self):
        self.assertEqual(anim.runs([(0, 4), (1, 4), (5, 4)]), [[4, 2, 0, 1], [4, 1, 5, 5]])

    def test_no_cycle_in_a_single_pass(self):
        self.assertEqual(anim.find_cycles([(i, i) for i in range(10)]), [])


class TrackingTests(unittest.TestCase):
    def test_entity_followed_by_palette_and_overlap_not_by_order(self):
        frames = [(0, [item(1, x=10), item(2, x=200, palettes=(9,))]),
                  (1, [item(3, x=202, palettes=(9,)), item(4, x=12)])]
        tracks = anim.track_entities(frames)
        self.assertEqual([[i.pattern for _, i in track] for track in tracks], [[1, 4], [2, 3]])

    def test_a_dropped_bomb_does_not_continue_the_helicopter(self):
        frames = [(0, [item(1, w=120, h=80)]), (1, [item(2, x=40, y=40, w=16, h=16)])]
        self.assertEqual(len(anim.track_entities(frames)), 2)

    def test_collect_finds_cycles_and_one_shots(self):
        frames = []
        for index in range(40):
            items = [item([10, 11, 12][index // 2 % 3])]                       # walking, whole session
            if index < 20:
                items.append(item(20 + min(index // 2, 6), x=150, palettes=(3,)))  # explosion, then gone
            frames.append((index, items))
        result = anim.collect(frames)
        self.assertEqual(result["cycles"][0].patterns, (10, 11, 12))
        self.assertEqual(result["one_shots"][0].patterns, (20, 21, 22, 23, 24, 25, 26))
        self.assertEqual(len(result["one_shots"][0].example), 7)

    def test_part_cycles(self):
        frames = []
        for index in range(60):
            legs = 100 + index // 2 % 4
            frames.append((index, [item(500 + index // 2 % 4, parts=((legs, 0, 0), (200, 2, -24)))]))
        result = anim.collect(frames)
        self.assertIn((100, 101, 102, 103), [a.patterns for a in result["part_cycles"]])


class ActionTests(unittest.TestCase):
    WALK = [10, 11, 12, 10, 11, 12]
    JUMP = [30, 31, 32, 33, 34]

    def frames(self, jumps=2):
        poses = []
        for number in range(jumps):
            poses += self.WALK * (number + 1) + self.JUMP       # walks of different lengths: not one long cycle
        poses += self.WALK
        return [(index, [item(pose)]) for index, pose in enumerate(p for p in poses for _ in range(2))]

    def test_an_action_between_cycles_seen_twice(self):
        result = anim.collect(self.frames(jumps=2))
        self.assertEqual([a.patterns for a in result["actions"]], [tuple(self.JUMP)])
        self.assertEqual(result["actions"][0].count, 2)
        self.assertEqual(result["actions"][0].durations, (2, 2, 2, 2, 2))

    def test_an_action_seen_once_is_left_out(self):
        self.assertEqual(anim.collect(self.frames(jumps=1))["actions"], [])

    def test_poses_of_a_cycle_and_a_pose_coming_back_cut_an_action(self):
        sequence = [(i, pose) for i, pose in enumerate([1, 2, 3, 4, 9, 5, 6, 7, 8, 5, 6, 10])]
        found = anim.actions(sequence, cycle_poses={9})
        self.assertEqual([[run[0] for run in action] for action in found], [[1, 2, 3, 4], [5, 6, 7, 8]])

    def test_the_final_animation_is_no_action(self):
        sequence = [(i, pose) for i, pose in enumerate([1, 2, 3, 4, 5, 6, 7, 8])]
        self.assertEqual([[run[0] for run in a] for a in anim.actions(sequence, end=4)], [[1, 2, 3, 4]])


class SizeTests(unittest.TestCase):
    def test_specks_are_too_small_an_object_is_not(self):
        speck = np.zeros((8, 8), np.uint32)
        speck[2:4, 2:4] = 0xFF00FF00
        body = np.zeros((16, 16), np.uint32)
        body[2:12, 2:10] = 0xFF00FF00                                    # 80 pixels
        self.assertTrue(anim.too_small([speck, speck]))
        self.assertFalse(anim.too_small([speck, body]))

class NearDuplicateTests(unittest.TestCase):
    @staticmethod
    def pose(seed, width=12, height=20):
        rng = np.random.default_rng(seed)
        image = (0xFF000000 | rng.integers(0, 0xFFFFFF, (height, width))).astype(np.uint32)
        image[:, :2] = 0                                                  # an asymmetric outline
        return image

    def test_mirrored_and_from_another_pose(self):
        walk = [self.pose(k) for k in range(4)]
        other_side = [image[:, ::-1] for image in walk[2:] + walk[:2]]
        self.assertTrue(anim.near_duplicate(walk, other_side, cycle=True))
        self.assertFalse(anim.near_duplicate(walk, other_side, cycle=False))   # an action starts where it starts

    def test_one_other_pose_among_many_is_still_the_same(self):
        walk = [self.pose(k) for k in range(10)]
        changed = walk[9].copy()
        changed[:10] = self.pose(99)[:10]                               # the last pose half different
        self.assertTrue(anim.near_duplicate(walk, walk[:9] + [changed], cycle=False))
        self.assertFalse(anim.near_duplicate(walk, walk[:9] + [self.pose(99)], cycle=False))   # all different
        self.assertFalse(anim.near_duplicate(walk, [self.pose(k + 50) for k in range(10)], cycle=True))

    def test_poses_of_other_sizes_are_other_animations(self):
        walk = [self.pose(k) for k in range(3)]
        self.assertFalse(anim.near_duplicate(walk, [self.pose(k, height=30) for k in range(3)], cycle=False))

class MoveTests(unittest.TestCase):
    def test_player_chosen_by_ram_x_and_usual_palette(self):
        frames, xs, moves = [], {}, {}
        for index in range(40):
            player = item(1 + index // 2 % 2, x=50 + index, palettes=(7,))
            enemy = item(9, x=40 + index, palettes=(4,))             # same place, other palette
            frames.append((index, [enemy, player] if index % 5 == 0 else [player]))
            xs[index] = 60 + index
            moves[index] = "right"
        result = anim.player_moves(frames, xs, moves)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].name, "right")
        self.assertEqual(result[0].patterns, (1, 2))


    def test_player_vanishing_during_a_move_gives_its_ending(self):
        frames, xs, moves = [], {}, {}
        for index in range(200):
            xs[index] = 60
            moves[index] = "idle" if index < 60 else "idle+vulnerable"
            if 140 <= index < 180:
                frames.append((index, []))                                     # dead: the player is gone
                continue
            if 120 <= index < 140:
                pattern = 10 + (index - 120) // 4                              # falls: 10..14
            else:
                pattern = 1 + index // 2 % 2                                   # breathing
            frames.append((index, [item(pattern, x=50, palettes=(7,))]))
        result = anim.player_moves(frames, xs, moves)
        names = [animation.name for animation in result]
        self.assertEqual(names, ["idle", "idle+vulnerable", "idle+vulnerable_end"])
        self.assertEqual(result[-1].patterns[-5:], (10, 11, 12, 13, 14))
        # the change from "idle" to the next move is no ending
        self.assertNotIn("idle_end", names)


    def test_next_life_at_once_ends_the_move_and_a_blinking_pose_counts_once(self):
        # Metal Slug with two players: x jumps to where the next life starts, with no frames missing; the body
        # blinks before it goes
        frames, xs, moves = [], {}, {}
        for index in range(260):
            moves[index] = "idle" if index < 60 else "idle+vulnerable"
            xs[index] = 60 if index < 160 else 200
            if 120 <= index < 140:
                pattern = 10 + (index - 120) // 4                              # falls: 10..14
            elif 140 <= index < 160:
                if index % 4 >= 2:
                    frames.append((index, []))                                 # the body blinks
                    continue
                pattern = 15
            else:
                pattern = 1 + index // 2 % 2
            frames.append((index, [item(pattern, x=xs[index] - 10, palettes=(7,))]))
        result = anim.player_moves(frames, xs, moves)
        ending = [animation for animation in result if animation.name == "idle+vulnerable_end"]
        self.assertEqual(len(ending), 1)
        self.assertEqual(ending[0].patterns[-6:], (10, 11, 12, 13, 14, 15))
    def test_a_short_respawn_before_a_jump_of_x_is_no_death(self):
        frames, xs, moves = [], {}, {}
        for index in range(200):
            moves[index] = "idle" if index < 60 else "idle+vulnerable"
            # the new life drops in at x 20 (frames 100-119), then x jumps to where it lands
            xs[index] = 60 if index < 100 else 20 if index < 120 else 200
            pattern = 20 + (index - 100) // 4 if 100 <= index < 120 else 1 + index // 2 % 2
            frames.append((index, [item(pattern, x=xs[index] - 10, palettes=(7,))]))
        names = [animation.name for animation in anim.player_moves(frames, xs, moves)]
        self.assertNotIn("idle+vulnerable_end", names)

    def test_feet_line_from_the_ram_y_drops_a_marker_over_the_head(self):
        frames, xs, ys, moves, samples = [], {}, {}, {}, []
        for index in range(200):
            xs[index], ys[index], moves[index] = 60, 300 + index % 30, "jump"
            feet = 500 - ys[index]                                              # bottom of the box = 500 - y
            player = item(1 + index // 2 % 2, x=50, y=feet - 32, palettes=(7,))
            marker = item(30, x=50, y=feet - 90, palettes=(7,))                # same palette, over the head
            frames.append((index, [marker, player] if index >= 100 else [player]))
            samples.append((player, ys[index]))
        self.assertEqual(anim.feet_line(samples), (500, -1))
        result = anim.player_moves(frames, xs, moves, player_y=ys)
        self.assertNotIn(30, {pattern for animation in result for pattern in animation.patterns})


class ApngTests(unittest.TestCase):
    def test_animated_png_with_alpha_and_durations(self):
        from PIL import Image

        red = np.full((4, 2), 0xFFFF0000, np.uint32)
        blue = np.full((2, 4), 0xFF0000FF, np.uint32)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "a" / "walk.png"
            anim.save_apng(path, [red, blue], (6, 12), [(-1, -4), (-2, -2)], fps=60)
            with Image.open(path) as image:
                self.assertEqual(image.n_frames, 2)
                self.assertEqual(image.size, (4, 4))
                self.assertEqual(image.info.get("duration"), 100)
                self.assertEqual(image.convert("RGBA").getpixel((0, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()
