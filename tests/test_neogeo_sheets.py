import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from pysg import neogeo_sheets as sheets
from pysg.app import capture_sampling_args, check_captured_session, experimental_family_profile, \
    neogeo_extraction_args
from pysg.boards import snk_neogeo as ng
from pysg.session_processing import summarize_graphics_report


def column(number, x, y, rows=2, tiles=None, palette=1, raw_y=None):
    tiles = tiles if tiles is not None else tuple((number * 10 + slot, palette, False, False) for slot in range(rows))
    return sheets.Column(number, x, y, rows, 15, 255, tiles, raw_y if raw_y is not None else y, rows)


class SplitAndGroupTests(unittest.TestCase):
    def test_scenery_layer_includes_columns_outside_the_run(self):
        run = [column(10 + k, 16 * k, -16, rows=16) for k in range(6)]
        wrapped = column(30, -9, -16, rows=16)                 # same layer, sprite numbers not consecutive
        tall_object = column(40, 100, 50, rows=16)              # tall but alone at its height
        scenery, objects = sheets.split_scenery(run + [wrapped, tall_object])
        self.assertEqual([c.number for c in scenery], [10, 11, 12, 13, 14, 15, 30])
        self.assertEqual([c.number for c in objects], [40])

    def test_short_runs_are_not_scenery(self):
        scenery, objects = sheets.split_scenery([column(k, 16 * k, 0, rows=16) for k in range(5)])
        self.assertEqual(scenery, [])
        self.assertEqual(len(objects), 5)

    def test_objects_group_consecutive_touching_columns_with_a_shared_palette(self):
        soldier = [column(1, 100, 50), column(2, 116, 50), column(3, 105, 63)]   # legs overlap the torso
        far = column(4, 250, 50)                                                    # same palette, far away
        other_palette = column(5, 266, 50, palette=9)
        groups = sheets.group_objects(soldier + [far, other_palette])
        self.assertEqual([[c.number for c in group] for group in groups], [[1, 2, 3], [4], [5]])

    def test_reflections_are_left_out_and_do_not_break_the_object(self):
        def part(number, x, y, codes, flip=False, zoom_y=255, palette=1):
            return sheets.Column(number, x, y, len(codes), 15, zoom_y,
                                 tuple((code, palette, False, flip) for code in codes), y, len(codes))

        soldier = [part(10, 50, 100, (1, 2)), part(11, 66, 100, (3, 4)), part(14, 50, 132, (5,))]
        water = [part(12, 50, 150, (2, 1), True, 127), part(13, 66, 150, (4, 3), True, 127)]
        columns = sorted(soldier + water, key=lambda one: one.number)
        self.assertEqual(sheets.reflections(columns), {12, 13})
        self.assertEqual([[one.number for one in group] for group in sheets.group_objects(columns)], [[10, 11, 14]])
        # the halves of a symmetric object have the same zoom
        ball = [part(20, 50, 100, (1, 2)), part(21, 50, 132, (2, 1), True)]
        self.assertEqual(len(sheets.group_objects(ball)[0]), 2)
        # not a copy of something above it: other tiles, another palette, another place
        for other in (part(21, 50, 132, (2, 9), True, 127), part(21, 50, 132, (2, 1), True, 127, palette=2),
                      part(21, 58, 132, (2, 1), True, 127)):
            self.assertEqual(sheets.reflections([ball[0], other]), set())

    def test_pattern_key_is_position_independent_and_trims_empty_slots(self):
        tiles = ((7, 1, False, False), (8, 1, False, False))
        a = [column(1, 10, 20, tiles=tiles), column(2, 26, 20, tiles=tiles)]
        b = [column(5, 200, 100, tiles=(None,) + tiles, rows=3), column(6, 216, 116, tiles=tiles)]
        self.assertEqual(sheets.pattern_layout(a), sheets.pattern_layout(b))
        self.assertEqual(sheets.layout_size(sheets.pattern_layout(a)), (32, 32))


class RefinementTests(unittest.TestCase):
    def graphics(self):
        tiles = np.zeros((4, 16, 16), np.uint8)
        tiles[1, :, :2] = 1          # opaque only on the left edge
        tiles[2, :, 14:] = 1         # opaque only on the right edge
        tiles[3, :, :] = 1
        return ng.NeoGeoGraphics(tiles, np.zeros((1, 8, 8), np.uint8), np.zeros((1, 8, 8), np.uint8),
                                 np.zeros(0x10000, np.uint8))

    def test_groups_are_split_where_pixels_do_not_touch(self):
        masks = sheets.ColumnMasks(self.graphics())
        left_edge = ((1, 1, False, False),)
        right_edge = ((2, 1, False, False),)
        # boxes touch, pixels 14 px apart (left-edge pixels of A, right-edge of B): two objects
        apart = [column(1, 0, 0, rows=1, tiles=left_edge), column(2, 16, 0, rows=1, tiles=right_edge)]
        self.assertEqual(len(sheets.group_objects(apart, masks)), 2)
        self.assertEqual(len(sheets.group_objects(apart)), 1)          # without masks: one box group
        # right edge of A against left edge of B: one object
        joined = [column(1, 0, 0, rows=1, tiles=right_edge), column(2, 16, 0, rows=1, tiles=left_edge)]
        self.assertEqual(len(sheets.group_objects(joined, masks)), 1)

    def test_lowest_level_keeps_one_merged_record(self):
        layout = ((0, 0, ((3, 1, False, False),)),)
        low, high = sheets.LevelCollection(), sheets.LevelCollection()
        low.objects[layout] = sheets.PatternRecord(layout, (0, 50), frames=2)
        high.objects[layout] = sheets.PatternRecord(layout, (0, 10), frames=5)
        high.objects[((0, 0, ((2, 1, False, False),)),)] = sheets.PatternRecord(layout, (0, 11), frames=1)
        collections = {2: high, 1: low}
        sheets.keep_lowest_level(collections)
        self.assertEqual(list(low.objects), [layout])
        self.assertEqual(low.objects[layout].frames, 7)
        self.assertEqual(low.objects[layout].first_seen, (0, 10))
        self.assertEqual(len(high.objects), 1)

    def test_identical_renderings_are_merged(self):
        graphics = self.graphics()
        palette = np.zeros(4096, np.uint16)
        palette[16:48] = 0x7FFF
        a = sheets.PatternRecord(((0, 0, ((3, 1, False, False),)),), (0, 1))
        b = sheets.PatternRecord(((0, 0, ((3, 2, False, False),)),), (0, 2))    # other palette, same colours
        a.observe(palette)
        b.observe(palette)
        b.observe(palette)
        merged = sheets.unique_images([a, b], graphics)
        self.assertEqual(len(merged), 1)
        self.assertIs(merged[0][0], b)
        self.assertEqual((b.frames, b.first_seen), (3, (0, 1)))

    def test_partial_copies_are_absorbed_by_the_larger_pattern(self):
        a, b, c = (((1, 1, False, False),),), (((2, 1, False, False),),), (((3, 1, False, False),),)
        hut = ((0, 0, a[0]), (16, 0, b[0]), (32, 8, c[0]))
        left_part = ((0, 0, a[0]), (16, 0, b[0]))                 # first two columns, as scrolling in
        right_part = ((0, 0, b[0]), (16, 8, c[0]))                # last two, other origin
        shifted = ((0, 0, b[0]), (16, 0, c[0]))                   # same tiles, other relative position: kept
        records = {key: sheets.PatternRecord(key, (0, n), frames=1) for n, key in
                   enumerate((left_part, hut, right_part, shifted))}
        self.assertEqual(sheets.drop_contained(records), 2)
        self.assertEqual(set(records), {hut, shifted})
        self.assertEqual(records[hut].frames, 3)
        self.assertEqual(records[hut].first_seen, (0, 0))

    def test_attract_ranks_after_the_levels(self):
        order = sorted([None, 0, 3, 1, 7], key=sheets.level_order)
        self.assertEqual(order, [1, 3, 7, 0, None])

    def test_stable_layer_needs_a_run_and_the_grid_phase(self):
        layer_columns = [column(10 + k, 3 + 16 * k, 200, rows=2, raw_y=300) for k in range(6)]
        on_grid = column(40, 3 + 16 * 10, 200, rows=2, raw_y=300)        # same layer, same phase, not in the run
        soldier = column(41, 70, 200, rows=2, raw_y=300)                  # same layer, other phase
        stable = sheets.stable_scenery_layers(Counter({(300, 2): 100, (50, 4): 2}), step_frames=5)
        self.assertEqual(stable, {(300, 2)})
        scenery, objects = sheets.split_scenery(layer_columns + [on_grid, soldier], stable)
        self.assertEqual([c.number for c in scenery], [10, 11, 12, 13, 14, 15, 40])
        self.assertEqual([c.number for c in objects], [41])
        # no run in this frame: nothing is scenery
        scenery, _ = sheets.split_scenery([on_grid, soldier], stable)
        self.assertEqual(scenery, [])


class RenderLayoutTests(unittest.TestCase):
    def test_render_uses_palette_and_flip(self):
        tiles = np.zeros((2, 16, 16), np.uint8)
        tiles[1, 0, 0] = 1
        graphics = ng.NeoGeoGraphics(tiles, np.zeros((1, 8, 8), np.uint8), np.zeros((1, 8, 8), np.uint8),
                                     np.zeros(0x10000, np.uint8))
        layout = ((0, 0, ((1, 3, True, False),)),)
        palette = np.zeros(16, np.uint16)
        palette[1] = 0x7FFF
        image = sheets.render_layout(layout, {3: palette}, graphics)
        self.assertEqual(image.shape, (16, 16))
        self.assertEqual(int(image[0, 15]), 0xFFFFFFFF)       # flipped: pixel moves to the right edge
        self.assertEqual(int(image[0, 0]), 0)                 # pen 0 stays transparent

    def test_most_frequent_colour_wins(self):
        record = sheets.PatternRecord(((0, 0, ((1, 2, False, False),)),), (0, 0))
        dark = np.zeros(4096, np.uint16)
        bright = np.zeros(4096, np.uint16)
        bright[32:48] = 0x7FFF
        record.observe(dark)
        record.observe(bright)
        record.observe(bright)
        self.assertEqual(int(record.main_colour()[2][0]), 0x7FFF)
        self.assertEqual(record.frames, 3)

    def test_shown_slots_of_full_size_and_shrunk_columns(self):
        zoomy = np.zeros(0x10000, np.uint8)
        zoomy[0xFF00:] = np.arange(256)
        zoomy[0x0F00:0x1000] = [(min(line, 15) // 4) << 4 for line in range(256)]   # 16 lines tall, 4 slots
        full = ng.SpriteEntry(1, 0, 16, 3, 15, 0xFF, 1)
        self.assertEqual(sheets.shown_slots(full, zoomy), [0, 1, 2])
        shrunk = ng.SpriteEntry(1, 0, 16, 32, 15, 0x0F, 1)
        self.assertEqual(sheets.shown_slots(shrunk, zoomy), [0, 1, 2, 3])


class IntegrationTests(unittest.TestCase):
    profile = {"setname": "mslug", "graphics": "neogeo", "capture_sampling": {"share_every": 5, "share_phase": 4},
               "graphics_options": {"scale": 2, "validate": True}}

    def test_capture_sampling_without_sampled_shares(self):
        self.assertEqual(capture_sampling_args(self.profile), ["-ShareEvery", "5", "-SharePhase", "4"])

    def test_extraction_args(self):
        self.assertEqual(
            neogeo_extraction_args(self.profile, [Path("s1")], Path("out")),
            ["neogeo", "s1", "--output-root", "out", "--scale", "2", "--validate"],
        )

    def test_capture_check_requires_the_neo_geo_items(self):
        complete = {"frame_items": [{"tag": tag} for tag in ng.SESSION_ITEMS]}
        check_captured_session(complete, self.profile)
        with self.assertRaises(RuntimeError):
            check_captured_session({"frame_items": [{"tag": "videoram"}]}, self.profile)

    def test_family_profile_from_the_saved_driver_source(self):
        hardware = json.loads(Path("families/hardware_profiles.json").read_text(encoding="utf-8"))
        draft = {"title": "Metal Slug", "rom_status": "verified", "hardware_analysis": {
            "status": "completed", "candidates": [], "machine": {"sourcefile": "neogeo/neogeo.cpp"}}}
        family = experimental_family_profile("mslug", draft, hardware)
        self.assertEqual(family["graphics"], "neogeo")
        self.assertEqual(family["hardware_profile"], "snk_neogeo")
        self.assertTrue(family["experimental"])
        self.assertEqual(capture_sampling_args(family), ["-ShareEvery", "5", "-SharePhase", "4"])

    def test_report_summary(self):
        report = {"observed_objects": 10, "scenery_columns": 4, "rom_tile_coverage": {"observed": 5, "nonempty": 50},
                  "scene_validation": {"s": {"exact_rgb_matches": 99, "screen_pixels": 100,
                                             "screenshots_validated": 2}}}
        self.assertEqual(
            summarize_graphics_report("neogeo_report.json", report),
            "Sprite: 10 oggetti, 4 colonne di fondale, tile ROM visti 5/50 (10.0%); Scena: 99.00% su 2 schermate",
        )


if __name__ == "__main__":
    unittest.main()
