import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from pysg import megadrive_sheets as sheets
from pysg.boards import sega_megadrive as md
from pysg.session import Session

PLANE_A, PLANE_B, WINDOW, SPRITES, HSCROLL = 0xC000, 0xE000, 0xD000, 0xF000, 0xFC00


def put_tile(vram: np.ndarray, index: int, pixels: np.ndarray) -> None:
    """Store an 8x8 pen tile: 2 words per row, high nibble = left pixel."""
    for row in range(8):
        for half in range(2):
            word = 0
            for x in range(4):
                word = (word << 4) | int(pixels[row, half * 4 + x])
            vram[index * 16 + row * 2 + half] = word


def solid(pen: int) -> np.ndarray:
    return np.full((8, 8), pen, np.uint8)


def blank_frame(h40: bool = True) -> md.MegaDriveFrame:
    regs = np.zeros(32, np.uint16)
    regs[1] = 0x44                      # display on, mode 5
    regs[2] = PLANE_A >> 10
    regs[3] = WINDOW >> 10
    regs[4] = PLANE_B >> 13
    regs[5] = SPRITES >> 9
    regs[12] = 0x81 if h40 else 0x00
    regs[13] = HSCROLL >> 10
    regs[16] = 0x01                     # 64 x 32 cells
    return md.MegaDriveFrame(np.zeros(md.VRAM_WORDS, np.uint16), np.zeros(64, np.uint16),
                             np.zeros(64, np.uint16), regs)


def put_entry(frame: md.MegaDriveFrame, base: int, column: int, row: int, entry: int, cells_w: int = 64) -> None:
    frame.vram[(base >> 1) + row * cells_w + column] = entry


def put_sprite(frame, number, x, y, tile, cells_w=1, cells_h=1, link=0, attr=0):
    base = (SPRITES >> 1) + number * 4
    frame.vram[base:base + 4] = [y + 128, ((cells_w - 1) << 10) | ((cells_h - 1) << 8) | link,
                                 attr | tile, x + 128]


class DecodeTests(unittest.TestCase):
    def test_tile_nibbles_left_to_right(self):
        vram = np.zeros(md.VRAM_WORDS, np.uint16)
        vram[16:18] = [0x1234, 0x5678]
        tiles = md.decode_tiles(vram)
        self.assertEqual(tiles[1, 0].tolist(), [1, 2, 3, 4, 5, 6, 7, 8])

    def test_cram_levels(self):
        rgb = md.cram_rgb(np.array([0x0EEE, 0x000E, 0x0E00, 0x0002], np.uint16))
        self.assertEqual(rgb[0].tolist(), [255, 255, 255])
        self.assertEqual(rgb[1].tolist(), [255, 0, 0])
        self.assertEqual(rgb[2].tolist(), [0, 0, 255])
        self.assertEqual(rgb[3].tolist(), [52, 0, 0])

    def test_screen_size_from_registers(self):
        self.assertEqual((blank_frame().width, blank_frame().height), (320, 224))
        frame = blank_frame(h40=False)
        frame.regs[1] |= 0x08
        self.assertEqual((frame.width, frame.height), (256, 240))

    def test_display_seen_during_the_frame_wins_over_register_1_at_its_end(self):
        frame = blank_frame()
        frame.regs[1] &= 0xFFBF           # switched off in the vertical blank (Gunstar Heroes)
        self.assertFalse(frame.display_enabled)
        frame.display_seen = True        # but on while the visible lines were drawn
        self.assertTrue(frame.display_enabled)
        frame.regs[1] |= 0x40
        frame.display_seen = False       # really blank for the whole frame
        self.assertFalse(frame.display_enabled)


class PlaneTests(unittest.TestCase):
    def test_plane_tile_palette_and_flip(self):
        frame = blank_frame()
        pixels = np.zeros((8, 8), np.uint8)
        pixels[0, 0] = 3
        put_tile(frame.vram, 1, pixels)
        put_entry(frame, PLANE_A, 0, 0, (2 << 13) | 1)
        put_entry(frame, PLANE_A, 1, 0, (1 << 13) | 0x0800 | 0x1000 | 1)   # flipped both ways
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 0], 2 * 16 + 3)
        self.assertEqual(pens[7, 15], 1 * 16 + 3)
        self.assertEqual(pens[0, 8], 0)

    def test_full_screen_and_per_line_horizontal_scroll(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_entry(frame, PLANE_B, 0, 0, 1)
        frame.vram[(HSCROLL >> 1) + 1] = 4                  # plane B moved 4 pixels right
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 3], 0)
        self.assertEqual(pens[0, 4], 1)
        frame.regs[11] = 0x03                               # per line: line 1 not scrolled
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 11], 1)
        self.assertEqual(pens[1, 0], 1)
        self.assertEqual(pens[1, 8], 0)

    def test_vertical_scroll_per_column(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_entry(frame, PLANE_A, 0, 1, 1)                  # cell row 1
        frame.regs[11] = 0x04
        frame.vsram[0] = 8                                  # column 0 of plane A scrolled up one cell
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 0], 1)
        self.assertEqual(pens[8, 0], 0)

    def test_window_replaces_plane_a_below_split(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_tile(frame.vram, 2, solid(2))
        for column in range(40):
            for row in range(28):
                put_entry(frame, PLANE_A, column, row, 1)
        put_entry(frame, WINDOW, 0, 25, 2)
        frame.regs[18] = 0x80 | 24                          # window from line 192 down
        pens = md.render_pens(frame)
        self.assertEqual(pens[100, 0], 1)
        self.assertEqual(pens[200, 0], 2)
        self.assertEqual(pens[192, 0], 0)                   # window row 24 is empty: plane A is not drawn

    def test_priority_order(self):
        frame = blank_frame()
        for index, pen in ((1, 1), (2, 2), (3, 3)):
            put_tile(frame.vram, index, solid(pen))
        put_entry(frame, PLANE_B, 0, 0, 0x8000 | 1)          # B high
        put_entry(frame, PLANE_A, 0, 0, 2)                   # A low
        put_sprite(frame, 0, 0, 0, 3)                        # sprite low
        self.assertEqual(md.render_pens(frame)[0, 0], 1)     # high plane B over low sprite and low A
        frame.vram[(SPRITES >> 1) + 2] |= 0x8000
        self.assertEqual(md.render_pens(frame)[0, 0], 3)     # high sprite over high B
        frame.regs[7] = 0x21
        frame.regs[1] = 0x04
        self.assertTrue((md.render_pens(frame) == 0x21).all())   # display off: backdrop only


class MapLayerTests(unittest.TestCase):
    def source(self, frame):
        from types import SimpleNamespace
        from pysg.md_maps import MegaDriveLayers

        session = SimpleNamespace(nframes=1, manifest={"screen": {"width": 320, "height": 224}})
        state = SimpleNamespace(frame=lambda index: frame, has=lambda index: True)
        with mock.patch.object(md, "MegaDriveSessionFrames", return_value=state):
            return MegaDriveLayers([session])

    def test_blocks_are_known_by_their_pixels_and_the_window_is_not_scenery(self):
        frame = blank_frame()
        half = solid(3)
        half[:, 4:] = 5
        put_tile(frame.vram, 1, half)
        put_tile(frame.vram, 9, half[:, ::-1])                  # the same picture elsewhere, mirrored
        base = (frame.reg(2) & 0x38) << 10
        for column, entry in ((4, 1), (8, 0x0800 | 9), (12, 0x2000 | 1)):
            put_entry(frame, base, column, 4, entry)
        frame.regs[18] = 0x80 | 24                              # scores from line 192
        source = self.source(frame)
        sample = source.samples((0, 0))[2]
        self.assertEqual(sample.period, tuple(8 * cells for cells in frame.plane_cells))
        self.assertIsNotNone(sample.cells[2, 2])
        self.assertEqual(sample.cells[2, 2], sample.cells[4, 2])
        self.assertNotEqual(sample.cells[2, 2], sample.cells[6, 2])     # another line of colours
        self.assertIsNone(sample.cells[0, 0])
        self.assertEqual(max(row for _, row in sample.cells), 11)
        self.assertTrue(source.hidden((0, 0))[192:].all())
        self.assertFalse(source.hidden((0, 0))[:192].any())


class SpriteTests(unittest.TestCase):
    def test_tiles_numbered_down_columns_and_flip(self):
        frame = blank_frame()
        for index in range(1, 5):
            put_tile(frame.vram, index, solid(index))
        put_sprite(frame, 0, 10, 20, 1, cells_w=2, cells_h=2)
        pens = md.render_pens(frame)
        self.assertEqual([pens[20, 10], pens[28, 10], pens[20, 18], pens[28, 18]], [1, 2, 3, 4])
        frame.vram[(SPRITES >> 1) + 2] |= 0x0800             # horizontal flip of the whole sprite
        pens = md.render_pens(frame)
        self.assertEqual([pens[20, 10], pens[20, 18]], [3, 1])

    def test_link_chain_and_first_sprite_on_top(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_tile(frame.vram, 2, solid(2))
        put_sprite(frame, 0, 0, 0, 1, link=5)
        put_sprite(frame, 5, 4, 0, 2, link=0)
        put_sprite(frame, 3, 100, 100, 2)                    # not in the chain
        self.assertEqual([s.index for s in md.sprite_list(frame)], [0, 5])
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 4], 1)
        self.assertEqual(pens[0, 9], 2)
        self.assertEqual(pens[100, 100], 0)

    def test_sprites_per_line_limit(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        for number in range(21):
            put_sprite(frame, number, number * 8, 0, 1, link=number + 1 if number < 20 else 0)
        pens = md.render_pens(frame)
        self.assertEqual(pens[0, 19 * 8], 1)
        self.assertEqual(pens[0, 20 * 8], 0)                 # the 21st sprite on the line is not drawn


class SheetTests(unittest.TestCase):
    def test_objects_are_runs_of_consecutive_touching_sprites(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_sprite(frame, 0, 0, 0, 1, link=1)          # hero: two sprites one above the other
        put_sprite(frame, 1, 0, 8, 1, link=2)
        put_sprite(frame, 2, 100, 0, 1, link=3)        # far away: another object
        put_sprite(frame, 3, 8, 0, 1)                  # touches the hero but comes later in the list
        tiles = md.decode_tiles(frame.vram)
        groups = sheets.group_sprites(sheets.visible_sprites(frame), tiles, {})
        self.assertEqual([[sprite.index for sprite in group] for group in groups], [[0, 1], [2], [3]])
        frame.vram[(SPRITES >> 1) + 1 * 4 + 2] = (1 << 13) | 1       # other palette line: apart
        groups = sheets.group_sprites(sheets.visible_sprites(frame), tiles, {})
        self.assertEqual(len(groups), 4)

    def test_contact_grouping_joins_touching_sprites_of_different_vram_blocks(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_tile(frame.vram, 40, solid(1))
        put_sprite(frame, 0, 0, 0, 1, link=1)          # head (tile 1)
        put_sprite(frame, 1, 0, 8, 40)                 # body touching it, tiles elsewhere in the VRAM (tile 40)
        tiles = md.decode_tiles(frame.vram)
        sprites = sheets.visible_sprites(frame)
        self.assertEqual(len(sheets.group_sprites(sprites, tiles, {})), 2)
        self.assertEqual(len(sheets.group_sprites(sprites, tiles, {}, sheets.GROUPING_CONTACT)), 1)

    def test_owner_grouping_keeps_touching_game_objects_apart(self):
        frame = blank_frame()
        put_tile(frame.vram, 1, solid(1))
        put_sprite(frame, 0, 0, 0, 1, link=1)          # soldier A: two sprites
        put_sprite(frame, 1, 0, 8, 1, link=2)
        put_sprite(frame, 2, 8, 0, 1, link=3)          # soldier B touches A
        put_sprite(frame, 3, 200, 0, 1, link=4)        # drawn by soldier A, far away: apart
        put_sprite(frame, 4, 100, 100, 1)              # unknown owner
        tiles = md.decode_tiles(frame.vram)
        sprites = sheets.visible_sprites(frame)
        owners = np.zeros(80, np.uint32)
        owners[[0, 1, 3]] = 0xFFCB00
        owners[2] = 0xFFCB60
        groups = sheets.group_sprites(sprites, tiles, {}, sheets.GROUPING_OWNER, owners)
        self.assertEqual([[sprite.index for sprite in group] for group in groups], [[0, 1], [2], [3], [4]])
        # without the data the owner grouping falls back to contact: A and B fused
        groups = sheets.group_sprites(sprites, tiles, {}, sheets.GROUPING_OWNER, None)
        self.assertEqual([[sprite.index for sprite in group] for group in groups], [[0, 1, 2], [3], [4]])

    def test_one_value_of_a_running_number_is_kept(self):
        images = {digit: np.full((8, 8), digit + 1, np.uint8) for digit in range(10)}

        def run(values, x=0):
            counters, collection = sheets.Counters(), sheets.LevelCollection()
            for frame, value in enumerate(values):
                group = [md.Sprite(int(digit), x + place * 8, 50, 128, 1, 1, 0)
                         for place, digit in enumerate(value)]
                key = value
                record = collection.objects.setdefault(key, sheets.PatternRecord(None, (0, frame)))
                record.frames += 1
                counters.add(group, images, key)
            return counters, collection

        counters, collection = run([f"{value:03d}" for value in range(100, 130)])
        self.assertEqual(counters.drop({None: collection}), 29)
        self.assertEqual(list(collection.objects), ["102"])             # the first with three different digits
        counters, collection = run([f"{value:03d}" for value in range(100, 130)])
        collection.objects["115"].frames += 1                           # also seen elsewhere
        self.assertEqual(counters.drop({None: collection}), 28)
        self.assertEqual(sorted(collection.objects), ["102", "115"])
        counters, collection = run([f"{value:03d}" for value in range(100, 112)])
        self.assertEqual(counters.drop({None: collection}), 0)          # a few texts in turn
        counters, collection = run([f"{value:02d}" for value in range(10, 40)])
        self.assertEqual(counters.drop({None: collection}), 0)          # two sprites: not a row

    def test_parts_of_one_object_use_one_block_of_vram_tiles(self):
        def sprite(x, y, w, h, tile):
            return md.Sprite(0, x, y, x + 128, w, h, (1 << 13) | tile)

        torso = sprite(213, 112, 3, 4, 0x6B9)
        self.assertTrue(sheets.same_object(torso, sprite(214, 144, 2, 2, 0x6C5)))     # legs: the next tiles
        self.assertFalse(sheets.same_object(torso, sprite(232, 131, 4, 4, 0x5BC)))    # a rock beside the hero
        self.assertFalse(sheets.same_object(sprite(214, 144, 2, 2, 0x6C5), sprite(228, 144, 2, 2, 0x478)))  # gem
        self.assertTrue(sheets.same_object(sprite(246, 63, 2, 2, 0x284), sprite(246, 57, 2, 2, 0x284)))   # bubbles
        self.assertTrue(sheets.same_object(sprite(64, 16, 4, 4, 0x400), sprite(96, 16, 4, 4, 0x410)))     # logo
        self.assertTrue(sheets.same_object(sprite(40, 120, 2, 2, 0x504), sprite(56, 120, 2, 2, 0x520)))   # text
        # two enemies whose frames were loaded one after the other, staggered: apart
        self.assertFalse(sheets.same_object(sprite(152, 43, 4, 4, 0x372), sprite(119, 49, 4, 4, 0x382)))
        self.assertFalse(sheets.same_object(sprite(143, 68, 3, 4, 0x288), sprite(122, 37, 3, 4, 0x294)))

    def test_group_pens_put_the_first_sprite_on_top_and_trim(self):
        frame = blank_frame()
        dot = np.zeros((8, 8), np.uint8)
        dot[7, 7] = 2
        put_tile(frame.vram, 1, dot)
        put_tile(frame.vram, 2, solid(3))
        put_sprite(frame, 0, 10, 10, 1, link=1)
        put_sprite(frame, 1, 10, 10, 2)
        tiles = md.decode_tiles(frame.vram)
        pens = sheets.group_pens(md.sprite_list(frame), tiles, {})
        self.assertEqual(pens.shape, (8, 8))
        self.assertEqual((pens[7, 7], pens[0, 0]), (2, 3))

    def test_plane_tiles_flipped_copies_are_one_tile(self):
        frame = blank_frame()
        pixels = np.zeros((8, 8), np.uint8)
        pixels[0, 0] = 5
        put_tile(frame.vram, 1, pixels)
        put_entry(frame, PLANE_A, 0, 0, 1)
        put_entry(frame, PLANE_A, 1, 0, 0x0800 | 1)
        put_entry(frame, PLANE_B, 0, 0, (2 << 13) | 1)
        self.assertEqual(sorted(sheets.plane_entries(frame, "plane_a").tolist()), [0, 1, 0x0801])

        class OneFrame:
            def __init__(self, frame):
                self.items = {md.ITEM_VRAM: [frame.vram]}
                self._frame = frame

            def has(self, index):
                return True

            def frame(self, index):
                return self._frame

            def owners(self, index):
                return None

        from unittest.mock import patch
        with patch.object(md, "MegaDriveSessionFrames", lambda session: OneFrame(frame)):
            collections = sheets.collect([object()])
        collection = collections[None]
        self.assertEqual(len(collection.planes["plane_a"]), 1)
        self.assertEqual(len(collection.planes["plane_b"]), 1)

    def test_contained_objects_are_absorbed(self):
        big = np.zeros((4, 4), np.int32)
        big[1:3, 1:3] = 7
        big[0, 0] = 1
        small = np.full((2, 2), 7, np.int32)
        records = {sheets.pens_key(p): sheets.PatternRecord(p, (0, i), frames=1) for i, p in enumerate((big, small))}
        self.assertEqual(sheets.drop_contained(records), 1)
        self.assertEqual(list(records), [sheets.pens_key(big)])
        self.assertEqual(records[sheets.pens_key(big)].frames, 2)


class SessionTests(unittest.TestCase):
    def write_session(self, root: Path) -> None:
        """Three frames: the sprite moves one pixel per frame, the screenshot at frame 3 shows frame 1."""
        frames = []
        for x in (5, 6, 7):
            frame = blank_frame()
            put_tile(frame.vram, 1, solid(1))
            put_sprite(frame, 0, x, 0, 1)
            frame.cram[1] = 0x0EEE
            frames.append(frame)
        items = []
        for tag, attr in ((md.ITEM_VRAM, "vram"), (md.ITEM_CRAM, "cram"), (md.ITEM_VSRAM, "vsram"),
                          (md.ITEM_REGS, "regs")):
            data = b"".join(np.asarray(getattr(f, attr), "<u2").tobytes() for f in frames)
            (root / f"item_{tag}.bin").write_bytes(data)
            items.append({"tag": tag, "device": ":gen_vdp", "name": attr, "file": f"item_{tag}.bin",
                          "size": len(data) // 3})
        screen = np.full((224, 320), 0xFF000000, np.uint32)
        screen[0:8, 5:13] = 0xFFFFFFFF
        (root / "shots").mkdir()
        screen.astype("<u4").tofile(root / "shots" / "000003.argb")
        (root / "frames.jsonl").write_text(
            '{"frame":1,"pal":-1,"shot":null}\n{"frame":2,"pal":-1,"shot":null}\n'
            '{"frame":3,"pal":-1,"shot":"shots/000003.argb"}\n', encoding="utf-8")
        (root / "palettes.bin").write_bytes(b"")
        (root / "manifest.json").write_text(json.dumps({
            "setname": "gods", "machine": "megadriv", "frames": 3, "screen": {"width": 320, "height": 224},
            "palette_entries": 0, "regions": [], "frame_shares": [], "frame_items": items, "family": "megadrive",
        }), encoding="utf-8")

    def test_validation_uses_the_state_two_frames_before(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root)
            session = Session.load(root)
            report = md.validate_session(session)
            self.assertEqual((report["screenshots_validated"], report["exact_screenshots"]), (1, 1))
            self.assertEqual(md.validate_session(session, lag=1)["exact_screenshots"], 0)

    def test_animation_objects_follow_the_sprite_frame_by_frame(self):
        from pysg import animation_studio as studio
        from pysg.megadrive_animations import MegaDriveObjects

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root)
            session = Session.load(root)
            studio.require_dense(session)                   # every frame saved: no error
            objects = studio.session_objects(session)
            self.assertIsInstance(objects, MegaDriveObjects)
            self.assertEqual(objects.shot_lag, 2)
            frames = list(objects.iter_frames())
            self.assertEqual([(index, [(item.x, item.y, item.w, item.h) for item in items])
                              for index, items in frames],
                             [(0, [(5, 0, 8, 8)]), (1, [(6, 0, 8, 8)]), (2, [(7, 0, 8, 8)])])
            pattern = frames[0][1][0].pattern
            self.assertEqual(frames[2][1][0].pattern, pattern)     # the same picture: one pattern
            image = objects.render(pattern, 0)
            self.assertEqual(image.shape, (8, 8))
            self.assertEqual(int(image[0, 0]), 0xFFFFFFFF)           # CRAM 0x0EEE = white
            self.assertEqual(studio.session_fps(session), studio.DEFAULT_FPS)
            del objects, frames, image, session             # memory-mapped files: closed before the folder goes
            import gc

            gc.collect()

    def test_animations_need_the_vram_of_every_frame(self):
        from pysg import animation_studio as studio

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            manifest["frame_items"][0]["every"] = 5
            manifest["screen"]["refresh"] = 49.701459
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            session = Session.load(root)
            with self.assertRaises(SystemExit):
                studio.require_dense(session)
            self.assertEqual(studio.session_fps(session), 49.701)

    def test_missing_items(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            manifest["frame_items"] = manifest["frame_items"][1:]
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                md.MegaDriveSessionFrames(Session.load(root))


if __name__ == "__main__":
    unittest.main()
