import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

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

    def test_a_pose_cut_at_the_start_or_end_keeps_its_usual_duration(self):
        # walking 5 frames a pose; the capture begins on the last frame of pose 1, the walk stops in the middle of 4
        poses = [1] + [2] * 5 + [3] * 5 + [4] * 5 + ([1] * 5 + [2] * 5 + [3] * 5 + [4] * 5) * 2 + [1] * 5 + [4] * 2
        patterns, durations, repetitions, _ = anim.find_cycles([(i, pose) for i, pose in enumerate(poses)])[0]
        self.assertEqual((patterns, durations, repetitions), ((1, 2, 3, 4), (5, 5, 5, 5), 3))
        two = [1] + [2] * 5 + [3] * 5 + [1] * 5 + [2] * 5 + [3] * 2
        self.assertEqual(anim.find_cycles([(i, pose) for i, pose in enumerate(two)])[0][1], (5, 5, 5))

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

class FlagTests(unittest.TestCase):
    def test_a_cycle_seen_many_times_in_the_middle_of_the_screen_is_reliable(self):
        frames = [(index, [item([10, 11, 12][index // 2 % 3], x=100, y=80)]) for index in range(60)]
        cycle = anim.collect(frames, screen=(320, 224))["cycles"][0]
        self.assertEqual(cycle.flags, set())

    def test_a_cycle_repeated_twice_at_the_screen_edge(self):
        frames = [(index, [item([10, 11, 12][index // 2 % 3], x=0)]) for index in range(12)]
        flags = anim.collect(frames, screen=(320, 224))["cycles"][0].flags
        self.assertEqual(flags, {anim.FLAG_FEW_REPEATS, anim.FLAG_SCREEN_EDGE})

    def test_a_one_shot_seen_once_from_the_first_frame_with_a_blink(self):
        frames = []
        for index in range(40):
            items = [item(1, x=10, palettes=(5,))]
            if index < 14 and index != 9:                                      # blinks off at frame 9
                items.append(item(20 + index // 2, x=150, palettes=(3,)))
            frames.append((index, items))
        shot = anim.collect(frames, screen=(320, 224))["one_shots"][0]
        self.assertEqual(shot.flags, {anim.FLAG_SEEN_ONCE, anim.FLAG_STRETCH_EDGE, anim.FLAG_GAPS})

    def test_size_jump_and_palette_change(self):
        boxes = [item(1, w=16, h=16, palettes=(1,)), item(2, w=40, h=40, palettes=(2,))]
        self.assertEqual(anim.occurrence_flags(boxes, None), {anim.FLAG_SIZE_JUMP, anim.FLAG_PALETTE_CHANGE})
        self.assertEqual(anim.occurrence_flags(boxes, None, whole=False), set())
        self.assertEqual(anim.occurrence_flags(boxes, None, sizes=False), {anim.FLAG_PALETTE_CHANGE})
        growing = [item(1, w=16, h=16 + 4 * step) for step in range(8)]         # grows slowly: no jump
        self.assertEqual(anim.occurrence_flags(growing, None), set())

    def test_merged_alone_is_still_reliable(self):
        self.assertTrue(anim.reliable({anim.FLAG_MERGED}))
        self.assertFalse(anim.reliable({anim.FLAG_MERGED, anim.FLAG_GAPS}))


class PickTests(unittest.TestCase):
    def test_the_smallest_object_under_the_click_is_followed(self):
        frames = [(index, [item(1, x=0, y=0, w=200, h=200, palettes=(9,)),
                           item(10 + index % 2, x=50 + index, y=60, palettes=(4,))]) for index in range(10)]
        track = anim.picked_track(frames, 5, 60, 70)
        self.assertEqual([index for index, _ in track], list(range(10)))
        self.assertEqual({i.pattern for _, i in track}, {10, 11})
        self.assertEqual(anim.picked_track(frames, 5, 300, 300), [])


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



class GifTests(unittest.TestCase):
    def test_gif_delays_keep_the_real_length(self):
        from pysg.animation_studio import gif_delays

        self.assertEqual(gif_delays([6, 6, 6], 60), [100, 100, 100])
        delays = gif_delays([5] * 12, 59.185606)               # 84.48 ms each: 80 or 90, the total kept
        self.assertTrue(set(delays) <= {80, 90})
        self.assertAlmostEqual(sum(delays), 60 * 1000 / 59.185606, delta=10)
        self.assertEqual(gif_delays([1, 1], 60), [20, 20])       # browsers slow down shorter delays

    def test_gif_keeps_colours_and_transparency(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        import numpy as np
        from PIL import Image

        from pysg.animation_studio import save_gif

        frames = []
        for colour in ((255, 0, 0), (0, 128, 255)):
            frame = np.zeros((8, 6, 4), dtype=np.uint8)
            frame[2:6, 1:5] = (*colour, 255)
            frames.append(frame)
        with TemporaryDirectory() as folder:
            path = save_gif(Path(folder) / "a.gif", frames, [3, 9], 60)
            with Image.open(path) as image:
                self.assertEqual(image.n_frames, 2)
                for index, frame in enumerate(frames):
                    image.seek(index)
                    back = np.asarray(image.convert("RGBA"))
                    self.assertTrue(np.array_equal(back[..., 3] > 0, frame[..., 3] > 0))
                    self.assertTrue(np.array_equal(back[back[..., 3] > 0][:, :3], frame[frame[..., 3] > 0][:, :3]))
                image.seek(1)
                self.assertEqual(image.info.get("duration"), 150)

if __name__ == "__main__":
    unittest.main()


class Cps2EntityTests(unittest.TestCase):
    def test_entries_join_by_colour_group_or_same_box(self):
        from pysg.cps2_animations import box, entities

        body = (3, False, False, ((10, 0, 0), (11, 16, 0)))
        wing = (3, False, False, ((12, 33, 0),))            # same group, touching
        layer = (4, False, False, ((20, 0, 0), (21, 16, 0)))   # other group, same box as the body
        bullet = (4, False, False, ((30, 40, 0),))          # other group, touching the wing only
        far = (3, False, False, ((40, 200, 100),))
        groups = entities([body, wing, layer, bullet, far])
        self.assertEqual(sorted(len(group) for group in groups), [1, 1, 3])
        self.assertEqual(box([body]), (0, 0, 32, 16))


class StreamingTests(unittest.TestCase):
    def frames(self):
        frames = []
        for index in range(300):
            items = [item([10, 11, 12][index // 2 % 3])]                         # walks the whole stretch
            wave = index // 60                                                   # an enemy a second, exploding
            if index % 60 < 40:
                items.append(item(30 + (index % 60) // 4, x=150 + wave, palettes=(3,)))
            if 100 <= index < 160:                                               # jumps twice
                items.append(item(50 + (index - 100) % 30 // 5, x=250, palettes=(5,)))
            frames.append((index, items))
        return frames

    def test_tracks_are_given_back_as_soon_as_they_close(self):
        seen = []

        def source():
            for index, items in self.frames():
                seen.append(index)
                yield index, items

        for number, track in anim.iter_tracks(source()):
            if track[-1][0] < 250:
                # a closed track comes out a few frames after its entity left, not at the end
                self.assertLessEqual(seen[-1], track[-1][0] + anim.MAX_GAP + 2)

    def test_a_generator_gives_the_same_animations_as_a_list(self):
        def summary(result):
            return {kind: [(a.patterns, a.durations, a.count, a.example, sorted(a.flags)) for a in found]
                    for kind, found in result.items()}

        self.assertEqual(summary(anim.collect(iter(self.frames()), screen=(320, 224))),
                         summary(anim.collect(self.frames(), screen=(320, 224))))
        self.assertTrue(anim.collect(self.frames())["one_shots"])

    def test_the_picked_track_stops_reading_once_closed(self):
        read = []

        def source():
            for index, items in self.frames():
                read.append(index)
                yield index, items

        track = anim.picked_track(source(), 10, 160, 20)
        self.assertEqual(track[0][1].palettes, frozenset((3,)))
        self.assertLess(read[-1], 60)


class ProposalCleanupTests(unittest.TestCase):
    @staticmethod
    def pose(value, width=3, mirror=False):
        image = np.zeros((4, width), np.uint32)
        image[1:3, :] = 0xFF000000 | value
        image[1, 0] = 0xFF00FF00          # not symmetric: a mirrored pose differs
        return image[:, ::-1] if mirror else image

    def entry(self, values, mirror=False):
        return {"images": [self.pose(v, mirror=mirror) for v in values], "flags": set(), "count": 1}

    def test_animations_inside_richer_ones_are_dropped_across_kinds(self):
        from pysg import animation_studio as studio

        found = {kind: {} for kind in studio.KINDS}
        found["cycles"]["spin"] = self.entry([1, 2, 3, 4])
        found["one_shots"]["spin_end"] = self.entry([3, 4, 1, 2])          # same pictures, another order
        found["part_cycles"]["half"] = self.entry([2, 3], mirror=True)     # mirrored, inside the spin
        found["actions"]["other"] = self.entry([5, 6, 7, 8])
        studio.drop_contained(found)
        self.assertEqual({kind: sorted(entries) for kind, entries in found.items() if entries},
                         {"cycles": ["spin"], "actions": ["other"]})
        self.assertIn(anim.FLAG_MERGED, found["cycles"]["spin"]["flags"])
        self.assertNotIn(anim.FLAG_MERGED, found["actions"]["other"]["flags"])

    def test_a_cycle_stays_when_a_one_shot_holds_its_poses_and_more(self):
        from pysg import animation_studio as studio

        found = {kind: {} for kind in studio.KINDS}
        found["cycles"]["walk"] = self.entry([1, 2, 3, 4])
        found["one_shots"]["walk_off_screen"] = self.entry([1, 2, 3, 4, 9, 10])   # the walk, then cut by the edge
        found["part_cycles"]["legs"] = self.entry([1, 2], mirror=True)          # still inside the walk cycle
        studio.drop_contained(found)
        self.assertEqual({kind: sorted(entries) for kind, entries in found.items() if entries},
                         {"cycles": ["walk"], "one_shots": ["walk_off_screen"]})

    def test_rename_and_delete(self):
        import json

        from pysg import animation_studio as studio

        with TemporaryDirectory() as folder:
            session = Path(folder) / "game_stretch_1-10"
            custom = session / studio.CUSTOM
            custom.mkdir(parents=True)
            for suffix in (".png", "_strip.png"):
                (custom / f"walk{suffix}").write_bytes(b"x")
            (custom / "walk.json").write_text(json.dumps({"name": "walk"}))
            renamed = studio.rename_animation(custom / "walk.png", "Ruby flying")
            self.assertEqual(renamed.name, "Ruby_flying.png")
            self.assertEqual(sorted(p.name for p in custom.iterdir()),
                             ["Ruby_flying.json", "Ruby_flying.png", "Ruby_flying_strip.png"])
            self.assertEqual(json.loads((custom / "Ruby_flying.json").read_text())["name"], "Ruby_flying")
            (custom / "run.png").write_bytes(b"x")
            with self.assertRaises(ValueError):
                studio.rename_animation(custom / "run.png", "Ruby flying")
            studio.delete_animation(renamed)
            self.assertEqual([p.name for p in custom.iterdir()], ["run.png"])

            proposals = session / studio.PROPOSALS
            (proposals / "cycles").mkdir(parents=True)
            (proposals / "cycles" / "001.png").write_bytes(b"x")
            (proposals / "cycles" / "002.png").write_bytes(b"x")
            report = {"cycles": [{"file": "cycles/001.png"}, {"file": "cycles/002.png"}]}
            (proposals / studio.REPORT_FILE).write_text(json.dumps(report))
            studio.rename_animation(proposals / "cycles" / "002.png", "Propeller")
            studio.delete_animation(proposals / "cycles" / "001.png")
            self.assertEqual(studio.load_proposals(session)["cycles"], [{"file": "cycles/002.png", "name": "Propeller"}])
            self.assertFalse((proposals / "cycles" / "001.png").exists())
