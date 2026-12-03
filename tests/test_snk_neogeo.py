import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from pysg.boards import snk_neogeo as ng
from pysg.session import DedupedFrames, Session, SparseShareFrames


def identity_zoomy() -> np.ndarray:
    """zoomy table where full size (zoom_y 0xFF) maps line L to tile L >> 4, row L & 15 (as the real ROM does)."""
    zoomy = np.zeros(0x10000, np.uint8)
    zoomy[0xFF00:0x10000] = np.arange(256, dtype=np.uint8)
    return zoomy


def sprite_tile_bytes(pixels: np.ndarray) -> bytes:
    """Encode a 16x16 pen tile in the C ROM layout (right half first, planes 0, 2, 1, 3, LSB = left pixel)."""
    out = bytearray(128)
    for half, columns in ((0, range(8, 16)), (1, range(0, 8))):
        for y in range(16):
            for byte, plane in enumerate((0, 2, 1, 3)):
                value = 0
                for bit, x in enumerate(columns):
                    value |= ((int(pixels[y, x]) >> plane) & 1) << bit
                out[half * 64 + y * 4 + byte] = value
    return bytes(out)


def fix_tile_bytes(pixels: np.ndarray) -> bytes:
    out = bytearray(32)
    for column, offset in enumerate((0x10, 0x18, 0x00, 0x08)):
        for y in range(8):
            out[offset + y] = int(pixels[y, 2 * column]) | (int(pixels[y, 2 * column + 1]) << 4)
    return bytes(out)


def make_graphics(sprite_tiles, fix_tiles) -> ng.NeoGeoGraphics:
    sprites = np.frombuffer(b"".join(sprite_tile_bytes(t) for t in sprite_tiles), np.uint8)
    fixed = np.frombuffer(b"".join(fix_tile_bytes(t) for t in fix_tiles), np.uint8)
    return ng.NeoGeoGraphics(ng.decode_sprite_tiles(sprites), ng.decode_fix_tiles(fixed),
                             ng.decode_fix_tiles(fixed), identity_zoomy())


def put_sprite(vram, number, x, y, rows, code, palette, attr_bits=0, sticky=False, zoom=0x0FFF):
    vram[ng.SCB1 + number * 64] = code & 0xFFFF
    vram[ng.SCB1 + number * 64 + 1] = (palette << 8) | ((code >> 16) << 4) | attr_bits
    vram[ng.SCB2 + number] = zoom
    vram[ng.SCB3 + number] = (((0x200 - y) & 0x1FF) << 7) | (0x40 if sticky else 0) | rows
    vram[ng.SCB4 + number] = x << 7


class DecodeTests(unittest.TestCase):
    def test_sprite_tile_halves_and_planes(self):
        tile = np.zeros((16, 16), np.uint8)
        tile[0, 0] = 1        # left half, plane 0
        tile[0, 15] = 8       # right half, plane 3
        tile[5, 3] = 6        # planes 1 and 2
        decoded = ng.decode_sprite_tiles(np.frombuffer(sprite_tile_bytes(tile), np.uint8))
        self.assertEqual(decoded.shape, (1, 16, 16))
        np.testing.assert_array_equal(decoded[0], tile)

    def test_right_half_is_stored_first(self):
        raw = np.zeros(128, np.uint8)
        raw[0] = 0x01         # byte 0x00, bit 0 -> column 8
        raw[0x40] = 0x01      # byte 0x40, bit 0 -> column 0
        decoded = ng.decode_sprite_tiles(raw)[0]
        self.assertEqual(decoded[0, 8], 1)
        self.assertEqual(decoded[0, 0], 1)

    def test_fix_tile_columns(self):
        tile = np.arange(64, dtype=np.uint8).reshape(8, 8) % 16
        decoded = ng.decode_fix_tiles(np.frombuffer(fix_tile_bytes(tile), np.uint8))
        np.testing.assert_array_equal(decoded[0], tile)
        raw = np.zeros(32, np.uint8)
        raw[0x10] = 0x21      # first byte column: left pixel 1, next 2
        self.assertEqual(ng.decode_fix_tiles(raw)[0, 0, :2].tolist(), [1, 2])

    def test_palette_matches_mame_resistor_tables(self):
        rgb = ng.palette_rgb(np.array([0x0000, 0x7FFF, 0x0F00, 0x4000, 0xFFFF], np.uint16))
        self.assertEqual(rgb[0].tolist(), [0, 0, 0])
        self.assertEqual(rgb[1].tolist(), [255, 255, 255])
        self.assertEqual(rgb[2].tolist(), [247, 0, 0])      # R = 0b11110
        self.assertEqual(rgb[3].tolist(), [8, 0, 0])        # R LSB only
        self.assertEqual(rgb[4].tolist(), [251, 251, 251])  # dark bit
        # normal channel table confirmed on Metal Slug screenshots
        self.assertEqual(ng.CHANNEL_TABLES[0, 0, :9].tolist(), [0, 8, 14, 22, 30, 38, 44, 52, 65])


class SpriteListTests(unittest.TestCase):
    def test_sticky_chain_advances_x_and_inherits_y(self):
        vram = np.zeros(ng.VRAM_WORDS, np.uint16)
        put_sprite(vram, 1, 100, 40, 2, 0, 0)
        put_sprite(vram, 2, 0, 0, 0, 0, 0, sticky=True, zoom=0x07FF)   # 8 columns wide
        put_sprite(vram, 3, 0, 0, 0, 0, 0, sticky=True)
        entries = ng.sprite_entries(vram)
        self.assertEqual((entries[1].x, entries[1].y, entries[1].rows), (100, 40, 2))
        self.assertEqual((entries[2].x, entries[2].y, entries[2].rows, entries[2].chain), (116, 40, 2, 1))
        self.assertEqual((entries[3].x, entries[3].zoom_x, entries[3].chain), (124, 15, 1))

    def test_wrapping_sprite_covers_top_lines(self):
        entry = ng.SpriteEntry(0, 0, 500, 2, 15, 255, 0)      # lines 500..531 -> wraps to 0..19
        self.assertTrue(ng.sprite_covers_line(entry, 10))
        self.assertFalse(ng.sprite_covers_line(entry, 20))
        self.assertEqual(ng.sprite_line_source(entry, 16, identity_zoomy()), (1, 12))


class RenderTests(unittest.TestCase):
    def setUp(self):
        blank = np.zeros((16, 16), np.uint8)
        arrow = np.zeros((16, 16), np.uint8)
        arrow[0, 0] = 3
        arrow[15, 15] = 5
        solid_fix = np.full((8, 8), 2, np.uint8)
        self.graphics = make_graphics([blank, arrow], [np.zeros((8, 8), np.uint8), solid_fix])

    def frame(self, vram):
        palette = np.zeros(2 * ng.PALETTE_BANK_WORDS, np.uint16)
        return ng.NeoGeoFrame(vram, palette)

    def test_sprite_position_flip_and_layers(self):
        vram = np.zeros(ng.VRAM_WORDS, np.uint16)
        put_sprite(vram, 1, 10, 16 + 4, 1, 1, palette=7)                     # screen y 4
        put_sprite(vram, 2, 40, 16, 1, 1, palette=9, attr_bits=0x3)          # h+v flip
        vram[ng.FIX_MAP + 39 * 32 + 2] = (1 << 12) | 1                       # fix tile at column 39, row 2
        pens = ng.render_pens(self.frame(vram), self.graphics)
        self.assertEqual(pens[4, 10], (7 << 4) | 3)
        self.assertEqual(pens[19, 25], (7 << 4) | 5)
        self.assertEqual(pens[0, 40], (9 << 4) | 5)        # flipped: bottom-right pixel at top-left
        self.assertEqual(pens[15, 55], (9 << 4) | 3)
        self.assertEqual(pens[100, 100], ng.BACKGROUND_PEN)
        self.assertEqual(pens[0, 312], (1 << 4) | 2)       # fix layer row 2 = screen line 0

    def test_fix_layer_covers_sprites_and_x_wraps(self):
        vram = np.zeros(ng.VRAM_WORDS, np.uint16)
        put_sprite(vram, 1, 0, 16, 1, 1, palette=4)
        vram[ng.FIX_MAP + 0 * 32 + 2] = (2 << 12) | 1
        put_sprite(vram, 2, 0x1F8, 40, 1, 1, palette=5)                      # starts 8 px left of the screen
        pens = ng.render_pens(self.frame(vram), self.graphics)
        self.assertEqual(pens[0, 0], (2 << 4) | 2)
        self.assertEqual(pens[24 + 15, 7], (5 << 4) | 5)                     # column 15 of the tile at x 7

    def test_auto_animation_replaces_low_code_bits(self):
        vram = np.zeros(ng.VRAM_WORDS, np.uint16)
        put_sprite(vram, 1, 0, 16, 1, 0x100, palette=1, attr_bits=0x8)
        tile = ng.sprite_tile(vram, 1, 0, animation_counter=13, animation_disabled=False)
        self.assertEqual(tile.code, 0x105)
        self.assertEqual(ng.sprite_tile(vram, 1, 0, 13, True).code, 0x100)
        vram[ng.SCB1 + 64 + 1] = (1 << 8) | 0x4
        self.assertEqual(ng.sprite_tile(vram, 1, 0, 13, False).code, 0x101)

    def test_palette_bank_offset(self):
        palette = np.zeros(2 * ng.PALETTE_BANK_WORDS, np.uint16)
        palette[ng.PALETTE_BANK_WORDS + ng.BACKGROUND_PEN] = 0x7FFF
        frame = ng.NeoGeoFrame(np.zeros(ng.VRAM_WORDS, np.uint16), palette, palette_bank=0x1000)
        self.assertEqual(ng.render_rgb(frame, self.graphics)[0, 0].tolist(), [255, 255, 255])


class SessionTests(unittest.TestCase):
    def write_session(self, root: Path, shot_matches: bool) -> None:
        """Two frames: VRAM saved every frame, screenshot at frame 2 drawn from the VRAM of frame 1."""
        blank = np.zeros((16, 16), np.uint8)
        dot = np.zeros((16, 16), np.uint8)
        dot[0, 0] = 1
        sprites = b"".join(sprite_tile_bytes(t) for t in (blank, dot))
        (root / "regions").mkdir()
        regions = []
        for tag, data in ((ng.SPRITE_REGION, sprites), (ng.FIXED_REGION, bytes(32)),
                          (ng.FIXED_BIOS_REGION, bytes(32)), (ng.ZOOMY_REGION, identity_zoomy().tobytes())):
            name = tag.strip(":").replace(":", "_") + ".bin"
            (root / "regions" / name).write_bytes(data)
            regions.append({"tag": tag, "file": f"regions/{name}", "size": len(data)})
        vram = np.zeros((2, ng.VRAM_WORDS), np.uint16)
        put_sprite(vram[0], 1, 5, 16, 1, 1, palette=1)
        put_sprite(vram[1], 1, 6, 16, 1, 1, palette=1)
        (root / "item_videoram.bin").write_bytes(vram.astype("<u2").tobytes())
        palette = np.zeros(2 * ng.PALETTE_BANK_WORDS, np.uint16)
        palette[0x11] = 0x7FFF
        (root / "item_paletteram.bin").write_bytes(palette.astype("<u2").tobytes())
        (root / "item_paletteram.idx").write_bytes(np.zeros(2, "<u4").tobytes())
        small = {"palette_bank": ("<u4", 0), "screen_shadow": ("<u1", 0), "auto_animation_counter": ("<u1", 0),
                 "auto_animation_disabled": ("<u1", 0), "fixed_layer_source": ("<u1", 1)}
        items = [
            {"tag": "videoram", "device": ":spritegen", "name": "0/m_videoram", "file": "item_videoram.bin",
             "size": ng.VRAM_WORDS * 2},
            {"tag": "paletteram", "device": ":", "name": "0/m_paletteram", "file": "item_paletteram.bin",
             "size": 16384, "index_file": "item_paletteram.idx", "unique": 1},
        ]
        for tag, (dtype, value) in small.items():
            (root / f"item_{tag}.bin").write_bytes(np.full(2, value, dtype).tobytes())
            items.append({"tag": tag, "device": ":", "name": tag, "file": f"item_{tag}.bin",
                          "size": np.dtype(dtype).itemsize})
        screen = np.full((224, 320), 0xFF000000, np.uint32)
        screen[0, 5 if shot_matches else 6] = 0xFFFFFFFF
        (root / "shots").mkdir()
        screen.astype("<u4").tofile(root / "shots" / "000002.argb")
        (root / "frames.jsonl").write_text(
            '{"frame":1,"pal":-1,"shot":null}\n{"frame":2,"pal":-1,"shot":"shots/000002.argb"}\n', encoding="utf-8")
        (root / "palettes.bin").write_bytes(b"")
        (root / "manifest.json").write_text(json.dumps({
            "setname": "mslug", "frames": 2, "screen": {"width": 320, "height": 224}, "palette_entries": 0,
            "regions": regions, "frame_shares": [], "frame_items": items, "family": "neogeo",
        }), encoding="utf-8")

    def test_validation_uses_the_vram_of_the_previous_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root, shot_matches=True)
            session = Session.load(root)
            self.assertIsInstance(session.item_frames("paletteram"), DedupedFrames)
            self.assertEqual(session.item_values("fixed_layer_source").tolist(), [1, 1])
            report = ng.validate_session(session)
            self.assertEqual(report["screenshots_validated"], 1)
            self.assertEqual(report["exact_screenshots"], 1)
            self.assertEqual(ng.validate_session(session, lag=0)["exact_screenshots"], 0)

    def test_sparse_items_and_missing_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_session(root, shot_matches=False)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            manifest["frame_items"][0].update({"every": 2, "phase": 2})   # only frame 2 saved...
            (root / "item_videoram.bin").write_bytes((root / "item_videoram.bin").read_bytes()[ng.VRAM_WORDS * 2:])
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            session = Session.load(root)
            self.assertIsInstance(session.item_frames("videoram"), SparseShareFrames)
            report = ng.validate_session(session)          # ...so the frame before the screenshot is missing
            self.assertEqual(report["screenshots_skipped_without_vram"], 1)
            manifest["frame_items"] = manifest["frame_items"][1:]
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                ng.NeoGeoSessionFrames(Session.load(root))


if __name__ == "__main__":
    unittest.main()
