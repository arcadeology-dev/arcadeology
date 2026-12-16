import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import json
import unittest

import numpy as np

from pysg import cps1_animations as cps1a
from pysg.boards import capcom_cps1 as cps1
from pysg.boards import capcom_cps2 as cps2


def ffight():
    return cps1.game_config("ffight")


def sprite_list(*entries, end=True):
    words = []
    for x, y, code, attr in entries:
        words += [x, y, code, attr]
    if end:
        words += [0, 0, 0, 0xFF00]
    words += [0] * (cps1.OBJECT_SIZE // 2 - len(words))
    return np.array(words, dtype="<u2").view(np.uint8)


def blank_graphics(tiles=0x8000):
    empty16 = np.full((tiles, 16, 16), cps1.TRANSPARENT, dtype=np.uint8)
    return cps2.Cps2TileGraphics(
        scroll1=np.full((tiles * 2, 8, 8), cps1.TRANSPARENT, dtype=np.uint8),
        scroll1_right=np.full((tiles * 2, 8, 8), cps1.TRANSPARENT, dtype=np.uint8),
        scroll2=empty16,
        scroll3=np.full((tiles // 4, 32, 32), cps1.TRANSPARENT, dtype=np.uint8),
    )


class Cps1ConfigTest(unittest.TestCase):
    def test_every_game_names_a_known_board_and_mapper(self):
        data = json.loads(cps1.config_file().read_text(encoding="utf-8"))
        self.assertIn("ffight", data["games"])
        for game in data["games"].values():
            self.assertIn(game["board"], data["boards"])
            self.assertIn(game["mapper"], data["mappers"])

    def test_final_fight_uses_cps_b_04_and_the_s224b_mapper(self):
        config = ffight()
        self.assertEqual(config.layer_control, 0x2E)
        self.assertEqual(config.priority, (0x26, 0x30, 0x28, 0x32))
        self.assertEqual(config.palette_control, 0x2A)
        self.assertEqual(config.layer_enable[:3], (0x02, 0x04, 0x08))
        self.assertTrue(config.supported)

    def test_a_clone_without_its_own_entry_takes_the_parent_configuration(self):
        self.assertEqual(cps1.game_config("no_such_clone", "ffight").setname, "ffight")
        with self.assertRaises(KeyError):
            cps1.game_config("no_such_game")

    def test_bank_mapper_keeps_each_layer_inside_its_ranges(self):
        config = ffight()
        # S224B: sprites 0x0000-0x43FF (codes shifted by 1), scroll1 0x4400-0x4BFF, scroll2 0x6000-0x7FFF (shift 1)
        self.assertEqual(cps1.map_code(config, "sprites", 0x1000), 0x1000)
        self.assertEqual(cps1.map_code(config, "sprites", 0x2200), -1)
        self.assertEqual(cps1.map_code(config, "scroll1", 0x4400), 0x4400)
        self.assertEqual(cps1.map_code(config, "scroll1", 0x4000), -1)
        self.assertEqual(cps1.map_code(config, "scroll2", 0x3000), 0x3000)
        self.assertEqual(cps1.map_code(config, "scroll2", 0x1000), -1)
        table = cps1.code_table(config, "scroll2")
        self.assertEqual(int(table[0x3000]), 0x3000)
        self.assertEqual(int(table[0x1000]), -1)


class Cps1SpriteTest(unittest.TestCase):
    def test_sprite_list_stops_at_the_end_marker(self):
        sprites = cps1.sprite_list(sprite_list((100, 50, 7, 3), (200, 60, 8, 4)))
        self.assertEqual([(s.x, s.y, s.code, s.attr) for s in sprites], [(100, 50, 7, 3), (200, 60, 8, 4)])

    def test_blocks_wrap_the_code_inside_its_16_column_row_and_flip(self):
        sprite = cps1.Cps1Sprite(0, 64 + 10, 16 + 20, 0x10E, 0x0100)       # 2x1 block, codes 0x10E, 0x10F
        self.assertEqual(cps1.sprite_tiles(sprite, 0x10E), [(0x10E, 10, 20), (0x10F, 26, 20)])
        wrapped = cps1.Cps1Sprite(0, 64, 16, 0x10F, 0x0100)              # 0x10F + 1 wraps to 0x100
        self.assertEqual([tile for tile, _, _ in cps1.sprite_tiles(wrapped, 0x10F)], [0x10F, 0x100])
        flipped = cps1.Cps1Sprite(0, 64, 16, 0x10E, 0x0120)              # x flip: the right tile comes first
        self.assertEqual([tile for tile, _, _ in cps1.sprite_tiles(flipped, 0x10E)], [0x10F, 0x10E])

    def test_first_entry_is_drawn_on_top(self):
        graphics = blank_graphics()
        graphics.scroll2[1][:] = 1
        graphics.scroll2[2][:] = 2
        objects = sprite_list((64, 16, 1, 0), (64 + 8, 16, 2, 0))
        pens, _, owner = cps1.sprite_pens(graphics, ffight(), objects, 64, 32)
        self.assertEqual(int(pens[0, 10]), 1)
        self.assertEqual(int(owner[0, 10]), 0)
        self.assertEqual(int(pens[0, 20]), 2)


class Cps1RenderTest(unittest.TestCase):
    def test_high_pens_of_the_layer_below_cover_the_sprites(self):
        config = ffight()
        graphics = blank_graphics()
        graphics.scroll2[1][:] = 5                           # sprite tile 1, pen 5
        tile = 0x6000 >> 1                                   # first scroll2 tile allowed by S224B
        graphics.scroll2[tile][:, :8] = 3                    # left half pen 3, right half pen 4
        graphics.scroll2[tile][:, 8:] = 4
        gfxram = np.zeros(cps2.GFXRAM_SIZE, dtype=np.uint8)
        words = gfxram.view(">u2")
        scroll2_base = 0x4000
        words[scroll2_base // 2:scroll2_base // 2 + 0x2000:2] = tile        # every scroll2 tile, group 0
        regs_a = np.zeros(0x40, dtype=np.uint8)
        a = regs_a.view(">u2")
        a[2] = scroll2_base >> 8                             # scroll2 base
        a[0x10 // 2] = 0                                     # scroll x
        a[0x22 // 2] = 0x0E                                  # video control: scroll2 and scroll3 on
        regs_b = np.zeros(0x40, dtype=np.uint8)
        b = regs_b.view(">u2")
        # order: scroll2 (2) below, then sprites (0), then scroll1 and scroll3 (disabled)
        b[config.layer_control // 2] = (2 << 6) | (0 << 8) | (1 << 10) | (3 << 12) | config.layer_enable[1]
        b[config.priority[0] // 2] = 1 << 4                  # group 0: pen 4 is "high"
        palette = np.arange(0xC00, dtype=np.uint32)
        objects = sprite_list((64, 16, 1, 0))
        screen = cps1.render_frame(graphics, config, gfxram, regs_a, regs_b, objects, palette, 32, 16)
        self.assertEqual(int(screen[0, 0]) & 0xFFF, 5)        # sprite over pen 3
        self.assertEqual(int(screen[0, 12]) & 0xFFF, 0x400 + 4)   # pen 4 (high) covers the sprite

    def test_star_fields_scroll_cycle_and_need_the_stars_region(self):
        config = cps1.game_config("forgottn")
        stars = np.full(0x8000, 0x0F, dtype=np.uint8)            # colour & 0x1F == 0x0F: no dot
        stars[8 * 0x105] = 0x83          # field 1, offs 0x105: x = 32 + 3, y = 5; bit 7: 15-step cycle
        stars[8 * 0x002 + 4] = 0x21      # field 2, offs 2: x = 1, y = 2
        regs_a = np.zeros(0x40, dtype=np.uint8)
        a = regs_a.view(">u2")
        a[0x18 // 2] = (35 - cps1.SCREEN_ORIGIN_X - 4) & 0x1FF       # field 1 dot -> screen (4, 1)
        a[0x1A // 2] = (5 - cps1.SCREEN_ORIGIN_Y - 1) & 0xFF
        a[0x1C // 2] = (1 - cps1.SCREEN_ORIGIN_X - 7) & 0x1FF        # field 2 dot -> screen (7, 3)
        a[0x1E // 2] = (2 - cps1.SCREEN_ORIGIN_Y - 3) & 0xFF
        regs_b = np.zeros(0x40, dtype=np.uint8)
        b = regs_b.view(">u2")
        b[config.layer_control // 2] = config.layer_enable[3] | config.layer_enable[4]
        palette = np.arange(0xC00, dtype=np.uint32)
        objects = sprite_list()
        gfxram = np.zeros(cps2.GFXRAM_SIZE, dtype=np.uint8)

        def render(frame_number, layer_control=None):
            if layer_control is not None:
                b[config.layer_control // 2] = layer_control
            return cps1.render_frame(blank_graphics(), config, gfxram, regs_a, regs_b, objects, palette, 16, 8,
                                     stars, frame_number) & 0xFFF

        screen = render(16 * 16)                                  # step 16 % 15 = 1 for field 1, 0 for field 2
        self.assertEqual(int(screen[1, 4]), 0x800 + ((0x83 & 0xE0) >> 1) + 1)
        self.assertEqual(int(screen[3, 7]), 0xA00 + ((0x21 & 0xE0) >> 1))
        self.assertEqual(int((screen != cps1.BACKGROUND_PEN).sum()), 2)
        self.assertEqual(int(render(16 * 17)[3, 7]), 0xA00 + ((0x21 & 0xE0) >> 1) + 1)
        off = render(0, 0)                                         # CPS-B 01: one pair of bits for both fields
        self.assertTrue((off == cps1.BACKGROUND_PEN).all())
        no_rom = cps1.render_frame(blank_graphics(), config, gfxram, regs_a, regs_b, objects, palette, 16, 8)
        self.assertTrue(((no_rom & 0xFFF) == cps1.BACKGROUND_PEN).all())   # no stars region: no stars, as in MAME


class Cps1FlipScreenTest(unittest.TestCase):
    def test_bit_15_of_the_video_control_flips_the_screen(self):
        regs = np.zeros(0x40, dtype=np.uint8)
        self.assertFalse(cps1.flip_screen(regs))
        regs.view(">u2")[0x22 // 2] = 0x800E
        self.assertTrue(cps1.flip_screen(regs))

    def test_flipped_samples_are_counted_and_noted_in_the_summary(self):
        from pysg.session_processing import summarize_graphics_report

        normal, flipped = np.zeros(0x40, dtype=np.uint8), np.zeros(0x40, dtype=np.uint8)
        flipped.view(">u2")[0x22 // 2] = 0x8000

        class Session:
            def sampled_share_frames(self, tag):
                return [60, 120, 180], [normal, flipped, flipped]

        self.assertEqual(cps1.flipped_samples(Session()), 2)
        report = {"observed_object_patterns": 5, "patterns_with_palette_variants": 0,
                  "tilemaps": {"status": "no_gfxram_samples"}, "scene_validation": {"s": {
            "status": "validated", "exact_rgb_matches": 10, "screen_pixels": 10, "screenshots_validated": 1,
            "flip_screen": 3}}}
        self.assertIn("schermo capovolto in 3 schermate", summarize_graphics_report("cps1_report.json", report))


class Cps1BoardTest(unittest.TestCase):
    def test_out_of_range_tilemap_codes_are_beyond_every_decoded_set(self):
        board = cps1.Cps1Board(ffight())
        gfxram = np.zeros(cps2.GFXRAM_SIZE, dtype=np.uint8)
        regs = np.zeros(0x40, dtype=np.uint8)
        view = board.tilemap_view(gfxram, regs, 2, 16, 16)    # code 0 is outside scroll2's range in S224B
        self.assertTrue(np.all(view.code == board.OUT_OF_RANGE))

    def test_sprite_descriptors_carry_mapped_rom_tiles(self):
        board = cps1.Cps1Board(ffight())
        sprites = board.iter_sprite_objects(sprite_list((80, 40, 0x10E, 0x0105)))
        self.assertEqual(len(sprites), 1)
        self.assertEqual(sprites[0].tile_codes, (0x10E, 0x10F))
        self.assertEqual((sprites[0].width, sprites[0].height, sprites[0].color_group), (2, 1, 5))

    def test_consecutive_tiles_of_one_character_become_one_object(self):
        board = cps1.Cps1Board(ffight())
        board.empty_code = 0
        objects = sprite_list(
            (100, 50, 0x101, 3), (116, 50, 0x102, 3),      # top row
            (100, 66, 0x111, 3),                           # below the first: the grid hole stays empty
            (300, 50, 0x200, 3),                           # same colour, far away: another object
            (100, 82, 0x121, 4),                           # touching, other colour: another object
        )
        sprites = board.iter_sprite_objects(objects)
        self.assertEqual(len(sprites), 3)
        self.assertEqual((sprites[0].width, sprites[0].height), (2, 2))
        self.assertEqual(sprites[0].tile_codes, (0x101, 0x102, 0x111, 0))
        self.assertEqual(sprites[1].tile_codes, (0x200,))
        self.assertEqual(sprites[2].color_group, 4)

    def test_entries_off_the_grid_or_repeated_start_a_new_object(self):
        board = cps1.Cps1Board(ffight())
        board.empty_code = 0
        sprites = board.iter_sprite_objects(sprite_list((100, 50, 0x101, 3), (108, 58, 0x102, 3),
                                                        (108, 58, 0x103, 3)))
        self.assertEqual(len(sprites), 3)


class Cps1ContactGroupingTest(unittest.TestCase):
    """The "contact" object grouping (Cadillacs and Dinosaurs): blocks off the 16-pixel grid, a colour per part."""

    def board(self):
        board = cps1.Cps1Board(ffight(), cps1.GROUPING_CONTACT)
        board.empty_code = 0
        return board

    def test_a_tile_over_another_one_is_kept(self):
        """A body on its own shadow, both on the same 16-pixel grid: the sheet showed the shadow only."""
        sprites = self.board().iter_sprite_objects(sprite_list((100, 50, 0x101, 0x0103), (100, 50, 0x180, 0x0003)))
        self.assertEqual(len(sprites), 1)
        tiles = list(zip(sprites[0].tile_codes, (part[:2] for part in sprites[0].parts)))
        self.assertEqual(len(tiles), 3)
        self.assertEqual([place for _, place in tiles], [(0, 0), (16, 0), (0, 0)])     # the body first: on top

    def test_touching_blocks_off_the_grid_are_one_object_with_parts(self):
        board = self.board()
        board.linked = {3: 3, 5: 3}
        entries = sprite_list(
            (100, 50, 0x101, 0x0103),          # 2x1 block, colour 3
            (108, 66, 0x111, 0x0005),          # 8 pixels to the right, below: colour 5, linked to 3
            (300, 50, 0x200, 0x0003),          # far away: another object
        )
        sprites = board.iter_sprite_objects(entries)
        self.assertEqual(len(sprites), 2)
        sprite = sprites[0]
        self.assertEqual(sprite.tile_codes, (0x101, 0x102, 0x111))
        self.assertEqual(sprite.parts, ((0, 0, 0), (16, 0, 0), (8, 16, 2)))     # x, y, colour group offset
        self.assertEqual((sprite.width, sprite.height, sprite.color_group), (2, 2, 3))
        self.assertEqual(sprites[1].parts, ())
        self.assertEqual(len(self.board().iter_sprite_objects(entries)), 3)     # not linked: two characters

    def test_an_entry_touching_two_objects_makes_them_one(self):
        sprites = self.board().iter_sprite_objects(sprite_list(
            (100, 50, 0x101, 3), (140, 50, 0x102, 3), (116, 58, 0x111, 0x0103)))     # head, tail, body
        self.assertEqual([sprite.tile_codes for sprite in sprites], [(0x101, 0x102, 0x111, 0x112)])

    def test_a_picture_of_mirrored_quarters_is_one_object(self):
        quarters = [(116, 66, 0x101, 0x0069), (100, 66, 0x101, 0x0049), (116, 50, 0x101, 0x0029),
                    (100, 50, 0x101, 0x0009)]
        smoke = (84, 50, 0x120, 0x1109)         # before it in the list, same colour, overlapping
        again = [(x + 24, y, code, attr) for x, y, code, attr in quarters]      # a second explosion over the first
        sprites = self.board().iter_sprite_objects(sprite_list(smoke, *quarters, *again))
        self.assertEqual([len(sprite.tile_codes) for sprite in sprites], [4, 4, 4])
        self.assertEqual({sprite.tile_codes for sprite in sprites[1:]}, {(0x101,) * 4})

    def test_characters_face_to_face_stay_apart(self):
        sprites = self.board().iter_sprite_objects(sprite_list((100, 50, 0x101, 0x0009), (116, 50, 0x101, 0x0029)))
        self.assertEqual(len(sprites), 2)

    def test_patterns_cut_by_the_screen_edge_are_left_out_when_seen_complete(self):
        full = (2, 1, (1, 2), False, False, ())
        half = (1, 1, (2,), False, False, ())
        other = (1, 1, (3,), False, False, ())
        placed = {full: [(1, 0, 0), (2, 16, 0)], half: [(2, 0, 0)], other: [(3, 0, 0)]}
        self.assertEqual(cps1.cut_patterns(placed, {full}), {half})
        self.assertEqual(cps1.cut_patterns(placed, {full, half}), set())     # seen alone inside the screen: kept
        sprite = cps2.Cps2Sprite(x=64 - 8, y=16, width=1, height=1, color_group=0, flip_x=False, flip_y=False,
                                 priority=0, tile_codes=(2,))
        self.assertFalse(cps1.whole_on_screen(sprite, [(2, 0, 0)], 384, 224))

    def soldiers(self, *places, color=0x0303):
        """A soldier is two 4x1 blocks (codes 0x100 + 0x110 or, posing, 0x120 + 0x130)."""
        entries = []
        for x, y, code in places:
            entries += [(x, y, code, color), (x, y + 16, code + 0x10, color)]
        return sprite_list(*entries)

    def split(self, frames, objects):
        board = self.board()
        nonempty = np.ones(0x8000, dtype=bool)
        board.learn_poses(frames, nonempty, 384, 224)
        return [(sprite.x, sprite.tile_codes[0]) for sprite in board.iter_sprite_objects(objects)]

    def test_overlapping_characters_seen_alone_are_split(self):
        both = self.soldiers((150, 60, 0x100), (170, 70, 0x120))
        self.assertEqual(len(self.board().iter_sprite_objects(both)), 1)
        alone = [self.soldiers((150, 60, 0x100)), self.soldiers((250, 80, 0x120))]
        self.assertEqual(self.split(alone + [both], both), [(150, 0x100), (170, 0x120)])
        self.assertEqual(len(self.split([both], both)), 1)                  # never seen alone: kept as it is

    def test_a_frequent_pose_is_split_from_an_unknown_one(self):
        both = self.soldiers((150, 60, 0x100), (170, 70, 0x120))
        alone = self.soldiers((150, 60, 0x100))
        self.assertEqual(len(self.split([alone] * 4 + [both], both)), 2)
        self.assertEqual(len(self.split([alone] * 3 + [both], both)), 1)
        self.assertEqual(len(self.split([alone] * 4 + [both] * 4, both)), 1)    # one picture, seen half drawn

    def test_linked_colors_of_the_profile(self):
        from unittest import mock

        with mock.patch("pysg.game_data.load_game_profiles",
                        return_value={"dino": {"graphics_options": {"linked_colors": [[30, 31]]}}}):
            self.assertEqual(cps1.profile_linked_colors("dino"), {30: 30, 31: 30})
            self.assertEqual(cps1.profile_linked_colors("ffight"), {})

    def test_an_entry_may_join_the_object_before_the_last_one(self):
        sprites = self.board().iter_sprite_objects(sprite_list(
            (100, 50, 0x101, 3), (300, 50, 0x200, 3), (100, 66, 0x111, 3)))     # a weapon drawn between two parts
        self.assertEqual([sprite.tile_codes for sprite in sprites], [(0x101, 0x111), (0x200,)])

    def test_grid_grouping_is_the_default(self):
        sprites = cps1.Cps1Board(ffight())
        sprites.empty_code = 0
        self.assertEqual(len(sprites.iter_sprite_objects(sprite_list((100, 50, 0x101, 0x0103),
                                                                     (108, 66, 0x111, 0x0005)))), 2)

    def test_blocks_crossing_the_wrap_point_stay_in_one_piece(self):
        sprite = cps1.Cps1Sprite(0, 0x1F8, 0x60, 0x100, 0x0200)          # 3x1 block from x 0x1F8
        tiles = cps1.unwrapped_tiles(cps1.sprite_tiles(sprite, 0x100))
        self.assertEqual([x for _, x, _ in tiles], [-72, -56, -40])
        inside = cps1.unwrapped_tiles(cps1.sprite_tiles(cps1.Cps1Sprite(0, 0x100, 0x60, 0x100, 0x0200), 0x100))
        self.assertEqual([x for _, x, _ in inside], [192, 208, 224])

    def test_profile_grouping_rejects_unknown_values(self):
        from unittest import mock

        with mock.patch("pysg.game_data.load_game_profiles",
                        return_value={"dino": {"graphics_options": {"object_grouping": "contact"}},
                                      "bad": {"graphics_options": {"object_grouping": "owner"}}}):
            self.assertEqual(cps1.profile_grouping("dino"), cps1.GROUPING_CONTACT)
            self.assertEqual(cps1.profile_grouping("dinoj", "dino"), cps1.GROUPING_CONTACT)
            self.assertEqual(cps1.profile_grouping("ffight"), cps1.GROUPING_GRID)
            with self.assertRaises(ValueError):
                cps1.profile_grouping("bad")


class FakeSession:
    def __init__(self, family="cps1", every=1):
        self.manifest = {"family": family, "frame_items": [{"tag": cps1.SPRITE_LIST_ITEM, "every": every}]}

    def has_item(self, tag):
        return any(item["tag"] == tag for item in self.manifest["frame_items"])


def objects_with(frames, opaque=(0x101, 0x102, 0x111, 0x200, 0x300)):
    objects = cps1a.Cps1Objects.__new__(cps1a.Cps1Objects)
    objects.config = ffight()
    objects.tiles = np.full((0x8000, 16, 16), cps1.TRANSPARENT, dtype=np.uint8)
    for code in opaque:
        objects.tiles[cps1.map_code(objects.config, "sprites", code)] = 1
    objects.codes = cps1.code_table(objects.config, "sprites")
    objects._empty = {}
    objects.objects = frames
    objects.width, objects.height = 384, 224
    objects.layouts, objects._ids = [], {}
    return objects


class Cps1AnimationTest(unittest.TestCase):
    def test_dense_sessions_are_recognised(self):
        self.assertTrue(cps1a.is_cps1_session(FakeSession()))
        self.assertTrue(cps1a.dense(FakeSession()))
        self.assertFalse(cps1a.dense(FakeSession(every=5)))
        self.assertEqual(cps1a.missing_data(FakeSession()), [])

    def test_runs_of_entries_are_parts_and_later_entries_come_last(self):
        frame = sprite_list(
            (164, 66, 0x101, 3), (180, 66, 0x102, 3), (164, 82, 0x111, 3),     # one character: a run
            (300, 66, 0x200, 3),                                            # far away: another part
            (164, 98, 0x150, 3),                                            # empty tile: left out
        )
        entries = objects_with([frame]).entries(0)
        self.assertEqual(len(entries), 2)
        # MAME draws the first entry on top: the list is reversed, the character comes last
        self.assertEqual(entries[1][0], 3)
        self.assertEqual(len(entries[1][3]), 3)
        self.assertEqual(entries[1][3][0][1:], (164 - cps1.SCREEN_ORIGIN_X, 66 - cps1.SCREEN_ORIGIN_Y))
        self.assertEqual(len(entries[0][3]), 1)

    def test_tiles_partly_left_of_the_screen_keep_negative_coordinates_and_wrapped_ones_are_hidden(self):
        frame = sprite_list((56, 66, 0x300, 2), (0x1F8, 66, 0x300, 2))   # no wrap: x 504 is beyond the screen
        entries = objects_with([frame]).entries(0)
        self.assertEqual([entry[3][0][1] for entry in entries], [56 - cps1.SCREEN_ORIGIN_X])

    def test_frames_give_one_item_per_entity(self):
        frame = sprite_list((164, 66, 0x101, 3), (180, 66, 0x102, 3), (300, 66, 0x200, 3))
        frames = list(objects_with([frame, frame]).iter_frames())
        self.assertEqual([index for index, _ in frames], [0, 1])
        self.assertEqual(len(frames[0][1]), 2)
        self.assertEqual(frames[0][1][0].pattern, frames[1][1][0].pattern)


if __name__ == "__main__":
    unittest.main()
