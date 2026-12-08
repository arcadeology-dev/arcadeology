import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from pysg import __main__ as pysg_main
from pysg.boards import capcom_cps2
from pysg.boards.capcom_cps2 import (
    Cps2LayerImage,
    Cps2Sprite,
    Cps2TileGraphics,
    cps2_priority_masks,
    render_tilemap_layer,
)
from pysg.gfx import GfxLayout, decode, element_count
from pysg.layout import Cell, Panel, Sheet, render_sheet
from pysg.session import Session


class CapcomCps2Tests(unittest.TestCase):
    def test_graphics_layout_matches_mame_cps2_16x16_four_plane_layout(self):
        self.assertEqual(element_count(capcom_cps2.SPRITE_LAYOUT, 0x1000000), 0x20000)

    def test_graphics_layout_decodes_most_significant_plane_bit(self):
        region = np.zeros(128, dtype=np.uint8)
        region[3] = 0x80

        decoded = decode(region, capcom_cps2.SPRITE_LAYOUT)

        self.assertEqual(int(decoded[0, 0, 0]), 8)

    def test_tilemap_layouts_match_cps_scroll_gfx_elements(self):
        self.assertEqual(element_count(capcom_cps2.SCROLL1_LAYOUT, 0x1000000), 0x40000)
        self.assertEqual(element_count(capcom_cps2.SPRITE_LAYOUT, 0x1000000), 0x20000)
        self.assertEqual(element_count(capcom_cps2.SCROLL3_LAYOUT, 0x1000000), 0x8000)

    def test_tilemap_renderer_applies_mame_scroll_origin_and_palette(self):
        gfxram = np.zeros(capcom_cps2.GFXRAM_SIZE, dtype=np.uint8)
        ram_words = gfxram.view(">u2")
        ram_words[0x4000 // 2 + 4:0x4000 // 2 + 6] = (1, 0)
        cps_a_regs = np.zeros(0x40, dtype=np.uint8)
        regs = cps_a_regs.view(">u2")
        regs[1] = 0x9040
        regs[6] = 0xffc0
        decoded_left = np.full((0x20002, 8, 8), 15, dtype=np.uint8)
        decoded_left[0x20001] = 1
        graphics = Cps2TileGraphics(
            scroll1=decoded_left,
            scroll1_right=np.full((0x20002, 8, 8), 15, dtype=np.uint8),
            scroll2=np.zeros((1, 16, 16), dtype=np.uint8),
            scroll3=np.zeros((1, 32, 32), dtype=np.uint8),
        )
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[0x201] = 0xff123456

        layer = render_tilemap_layer(
            gfxram,
            cps_a_regs,
            palette,
            graphics,
            layer=1,
            width=8,
            height=8,
        )

        self.assertTrue(layer.opaque.all())
        self.assertTrue(np.all(layer.pixels == 0xff123456))

    def test_tilemap_renderer_maps_flip_bits_to_mame_flip_yx_flags(self):
        gfxram = np.zeros(capcom_cps2.GFXRAM_SIZE, dtype=np.uint8)
        ram_words = gfxram.view(">u2")
        ram_words[0:2] = (0, 0)
        cps_a_regs = np.zeros(0x40, dtype=np.uint8)
        regs = cps_a_regs.view(">u2")
        regs[8] = 0x3c0
        regs[9] = 0x3f0
        graphics = Cps2TileGraphics(
            scroll1=np.zeros((1, 8, 8), dtype=np.uint8),
            scroll1_right=np.zeros((1, 8, 8), dtype=np.uint8),
            scroll2=np.full((0x10001, 16, 16), 15, dtype=np.uint8),
            scroll3=np.zeros((1, 32, 32), dtype=np.uint8),
        )
        graphics.scroll2[0x10000, 2, 5] = 1
        graphics.scroll2[0x10000, 4, 7] = 2
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[0x401] = 0xff123456
        palette[0x402] = 0xffabcdef

        for attr, expected in (
            (0x20, ((2, 10), (4, 8))),
            (0x40, ((13, 5), (11, 7))),
            (0x60, ((13, 10), (11, 8))),
        ):
            with self.subTest(attr=attr):
                ram_words[1] = attr
                layer = render_tilemap_layer(
                    gfxram,
                    cps_a_regs,
                    palette,
                    graphics,
                    layer=2,
                    width=16,
                    height=16,
                )

                self.assertEqual(int(layer.pixels[expected[0]]), 0xff123456)
                self.assertEqual(int(layer.pixels[expected[1]]), 0xffabcdef)

    def test_cps2_priority_masks_follow_mame_layer_order(self):
        order, masks = cps2_priority_masks(0x12ce, 0x2370)

        self.assertEqual(order, ((3, 2), (2, 3), (1, 7)))
        self.assertEqual(masks, (0xff, 0xfe, 0xfe, 0xfc, 0xf0, 0xf0, 0xf0, 0xf0))

    def test_cps2_scene_compositor_obeys_layer_sprite_priority(self):
        tile_layer = Cps2LayerImage(
            pixels=np.array([[0xff123456]], dtype=np.uint32),
            opaque=np.array([[True]]),
        )
        sprite = Cps2Sprite(
            x=0x40,
            y=0x10,
            width=1,
            height=1,
            color_group=0,
            flip_x=False,
            flip_y=False,
            priority=2,
            tile_codes=(0,),
        )
        decoded = np.ones((1, 16, 16), dtype=np.uint8)
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[1] = 0xffabcdef
        blocked_sources = np.zeros((1, 1), dtype=np.uint8)
        visible_sources = np.zeros((1, 1), dtype=np.uint8)

        blocked = pysg_main.compose_cps2_scene(
            {3: tile_layer},
            [sprite],
            decoded,
            palette,
            layer_control=0x12ce,
            sprite_priority=0x2370,
            width=1,
            height=1,
            source_ids=blocked_sources,
        )
        visible = pysg_main.compose_cps2_scene(
            {3: tile_layer},
            [
                Cps2Sprite(
                    x=0x40,
                    y=0x10,
                    width=1,
                    height=1,
                    color_group=0,
                    flip_x=False,
                    flip_y=False,
                    priority=4,
                    tile_codes=(0,),
                )
            ],
            decoded,
            palette,
            layer_control=0x12ce,
            sprite_priority=0x2370,
            width=1,
            height=1,
            source_ids=visible_sources,
        )

        self.assertEqual(int(blocked[0, 0]), 0xff123456)
        self.assertEqual(int(visible[0, 0]), 0xffabcdef)
        self.assertEqual(int(blocked_sources[0, 0]), 3)
        self.assertEqual(int(visible_sources[0, 0]), 4)

    def test_cps2_scene_compositor_draws_later_object_ram_entries_on_top(self):
        sprites = [
            Cps2Sprite(
                x=0x40,
                y=0x10,
                width=1,
                height=1,
                color_group=0,
                flip_x=False,
                flip_y=False,
                priority=4,
                tile_codes=(0,),
            ),
            Cps2Sprite(
                x=0x40,
                y=0x10,
                width=1,
                height=1,
                color_group=1,
                flip_x=False,
                flip_y=False,
                priority=4,
                tile_codes=(0,),
            ),
        ]
        decoded = np.ones((1, 16, 16), dtype=np.uint8)
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[1] = 0xff123456
        palette[capcom_cps2.COLOR_GRANULARITY + 1] = 0xffabcdef

        image = pysg_main.compose_cps2_scene(
            {},
            sprites,
            decoded,
            palette,
            layer_control=0x12ce,
            sprite_priority=0x2370,
            width=1,
            height=1,
        )

        self.assertEqual(int(image[0, 0]), 0xffabcdef)

    def test_cps2_scene_blocked_higher_entry_still_hides_lower_entries_like_mame(self):
        # MAME prio_transpen marks every opaque sprite pixel with priority 31, even when the
        # tilemap blocks it, so the lower-index sprite under it must not show through.
        tile_layer = Cps2LayerImage(
            pixels=np.array([[0xff123456, 0xff123456]], dtype=np.uint32),
            opaque=np.array([[True, True]]),
        )
        visible_low = Cps2Sprite(
            x=0x40, y=0x10, width=1, height=1, color_group=0,
            flip_x=False, flip_y=False, priority=4, tile_codes=(0,),
        )
        blocked_high = Cps2Sprite(
            x=0x40, y=0x10, width=1, height=1, color_group=1,
            flip_x=False, flip_y=False, priority=2, tile_codes=(1,),
        )
        decoded = np.ones((2, 16, 16), dtype=np.uint8)
        decoded[1, :, 1:] = 15  # the blocked sprite only covers column 0
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[1] = 0xffabcdef
        palette[capcom_cps2.COLOR_GRANULARITY + 1] = 0xff654321
        sources = np.zeros((1, 2), dtype=np.uint8)

        image = pysg_main.compose_cps2_scene(
            {3: tile_layer},
            [visible_low, blocked_high],
            decoded,
            palette,
            layer_control=0x12ce,
            sprite_priority=0x2370,
            width=2,
            height=1,
            source_ids=sources,
        )

        self.assertEqual(int(image[0, 0]), 0xff123456)
        self.assertEqual(int(sources[0, 0]), 3)
        self.assertEqual(int(image[0, 1]), 0xffabcdef)
        self.assertEqual(int(sources[0, 1]), 4)

    def test_graphics_decoder_handles_elements_across_chunk_boundary(self):
        layout = GfxLayout(
            width=1,
            height=1,
            total=4097,
            planes=1,
            planeoffset=(0,),
            xoffset=(0,),
            yoffset=(0,),
            charincrement=8,
        )
        region = np.zeros(4097, dtype=np.uint8)
        region[[0, -1]] = 0x80

        decoded = decode(region, layout)

        self.assertEqual(int(decoded[0, 0, 0]), 1)
        self.assertEqual(int(decoded[4096, 0, 0]), 1)

    def test_object_ram_expands_multitile_entries_and_stops_at_end_marker(self):
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        words = ram.view(">u2")
        words[:4] = (0x6000, 0x2000, 0x12f3, 0x1105)
        words[4:8] = (0, 0x8000, 0, 0)
        words[8:12] = (0, 0, 0x7777, 0x0001)

        tiles = capcom_cps2.iter_sprite_tiles(ram)

        self.assertEqual(
            [(tile.code, tile.color_group, tile.flip_x, tile.flip_y, tile.priority) for tile in tiles],
            [
                (0x112f3, 5, False, False, 3),
                (0x112f4, 5, False, False, 3),
                (0x11303, 5, False, False, 3),
                (0x11304, 5, False, False, 3),
            ],
        )

    def test_object_parser_preserves_sprite_grid_and_output_position(self):
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        ram.view(">u2")[:4] = (0x6000, 0x2000, 0x12f3, 0x1105)
        output = np.zeros(12, dtype=np.uint8)
        output.view(">u2")[4:6] = (0x40, 0x10)

        sprites = capcom_cps2.iter_sprite_objects(ram, output)

        self.assertEqual(len(sprites), 1)
        self.assertEqual(
            (
                sprites[0].x,
                sprites[0].y,
                sprites[0].width,
                sprites[0].height,
                sprites[0].color_group,
                sprites[0].priority,
                sprites[0].tile_codes,
            ),
            (0, 0, 2, 2, 5, 3, (0x112f3, 0x112f4, 0x11303, 0x11304)),
        )

    def test_object_parser_applies_mame_output_offset_to_marked_entries(self):
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        ram.view(">u2")[:4] = (0x0012, 0x0034, 0x0001, 0x0185)
        output = np.zeros(12, dtype=np.uint8)
        output.view(">u2")[4:6] = (0x40, 0x10)

        sprite = capcom_cps2.iter_sprite_objects(ram, output)[0]

        self.assertEqual((sprite.x, sprite.y, sprite.width, sprite.height), (0x52, 0x44, 2, 1))

    def test_object_parser_reorders_multitile_codes_for_both_flips(self):
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        ram.view(">u2")[:4] = (0, 0, 0x12f3, 0x1165)

        sprite = capcom_cps2.iter_sprite_objects(ram)[0]

        self.assertTrue(sprite.flip_x)
        self.assertTrue(sprite.flip_y)
        self.assertEqual(sprite.tile_codes, (0x1304, 0x1303, 0x12f4, 0x12f3))

    def test_object_parser_reads_mame_big_endian_share_bytes(self):
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        ram[:8] = (0x61, 0x2b, 0x00, 0x21, 0x10, 0xa8, 0x03, 0x1d)
        output = np.zeros(12, dtype=np.uint8)
        output[8:12] = (0x00, 0x40, 0x00, 0x10)

        sprite = capcom_cps2.iter_sprite_objects(ram, output)[0]

        self.assertEqual(
            (
                sprite.x,
                sprite.y,
                sprite.width,
                sprite.height,
                sprite.color_group,
                sprite.priority,
                sprite.tile_codes,
            ),
            (0x12b, 0x21, 4, 1, 0x1d, 3, (0x10a8, 0x10a9, 0x10aa, 0x10ab)),
        )

    def test_object_ram_size_is_validated(self):
        with self.assertRaisesRegex(ValueError, "Expected"):
            capcom_cps2.iter_sprite_tiles(np.zeros(16, dtype=np.uint8))

    def test_object_ram_bank_watch_decodes_low_bank_bit_from_either_byte(self):
        self.assertEqual(
            capcom_cps2.decode_object_ram_bank(np.array([0, 1], dtype=np.uint8)),
            1,
        )
        self.assertEqual(
            capcom_cps2.decode_object_ram_bank(np.array([1, 0], dtype=np.uint8)),
            1,
        )
        self.assertEqual(
            capcom_cps2.decode_object_ram_bank(np.array([0, 0], dtype=np.uint8)),
            0,
        )
        with self.assertRaisesRegex(ValueError, "Expected"):
            capcom_cps2.decode_object_ram_bank(np.array([1], dtype=np.uint8))

    def test_cps2_default_output_is_isolated_under_work_by_session(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = SimpleNamespace(
                path=Path("sessions") / "19xx_play_test",
                manifest={"setname": "19xx"},
            )

            with patch.object(pysg_main, "ROOT", root):
                output = pysg_main.cps2_out_dir(SimpleNamespace(out=None), session)

            self.assertEqual(
                output,
                root / "output" / "19xx" / "sprites" / "work" / "19xx_play_test",
            )
            self.assertTrue(output.is_dir())

    def test_cps2_grouped_sheets_are_published_to_sprites_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "work" / "19xx_play_test"
            output.mkdir(parents=True)
            grouped = output / "sheet_sprites_grouped.png"
            variants = output / "sheet_sprites_grouped_variants.png"
            report = output / "cps2_report.json"
            grouped.write_bytes(b"grouped")
            variants.write_bytes(b"variants")
            report.write_bytes(b"report")
            session = SimpleNamespace(
                path=Path("sessions") / "19xx_play_test",
                manifest={"setname": "19xx"},
            )

            with patch.object(pysg_main, "ROOT", root):
                published = pysg_main.publish_cps2_sheets(
                    output,
                    session,
                    [grouped.name, variants.name],
                )

            self.assertEqual(published, root / "output" / "19xx" / "sprites")
            self.assertEqual((published / grouped.name).read_bytes(), b"grouped")
            self.assertEqual((published / variants.name).read_bytes(), b"variants")
            self.assertFalse((published / report.name).exists())

    @staticmethod
    def _pattern_record(variant_count: int, palette_ids=None):
        image = np.ones((16, 16), dtype=np.uint32)
        return {
            "variants": [
                {
                    "image": image,
                    "samples": variant_count - index,
                    "color_groups": {index + 1},
                    "palette_ids": {palette_ids[index] if palette_ids else index},
                }
                for index in range(variant_count)
            ]
        }

    def test_cps2_variant_sheet_uses_one_row_per_pattern_like_other_profiles(self):
        records = [
            self._pattern_record(1),
            self._pattern_record(3),
            self._pattern_record(18),
        ]

        sheet = pysg_main.cps2_variant_sheet(records, cols=8, game_label="19XX", scale=1)

        panel = sheet.panels[0]
        self.assertEqual(len(sheet.panels), 1)
        self.assertEqual(panel.cols, 16)
        self.assertEqual(panel.row_labels, ["0001", "0002", "0002+"])
        self.assertEqual(len(panel.cells), 3 * 16)
        row1 = panel.cells[:16]
        self.assertEqual([cell.caption for cell in row1[:3]], ["*c1 P0", "c2 P1", "c3 P2"])
        self.assertTrue(all(cell.img is None for cell in row1[3:]))
        self.assertEqual(panel.cells[16].caption, "*c1 P0")
        self.assertEqual(panel.cells[32].caption, "c11 P16")
        self.assertIn("19XX", panel.title)
        rendered = render_sheet(sheet)
        self.assertGreater(rendered.size[1], 0)

    def test_cps2_variant_sheet_is_omitted_without_variants(self):
        records = [self._pattern_record(1), self._pattern_record(1)]

        self.assertIsNone(pysg_main.cps2_variant_sheet(records, 8, "19XX", 1))

    def test_cps2_grouped_sheet_frames_unknown_colour_patterns_in_red(self):
        from pysg.layout import HIGHLIGHT

        records = [self._pattern_record(1), self._pattern_record(1, palette_ids=[-1])]

        sheet = pysg_main.cps2_grouped_sheet(records, cols=8, game_label="19XX", scale=1)

        cells = sheet.panels[0].cells
        self.assertIsNone(cells[0].border)
        self.assertEqual(cells[1].border, HIGHLIGHT)
        self.assertIn("(1)", sheet.legend[1])
        self.assertEqual(len(sheet.legend), 2)
        with_coverage = pysg_main.cps2_grouped_sheet(records, 8, "19XX", 1, "NOT the complete sprite set")
        self.assertEqual(with_coverage.legend[2], "NOT the complete sprite set")

    def test_cps2_publish_removes_stale_paginated_variant_sheets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "work" / "19xx_play_test"
            output.mkdir(parents=True)
            (output / pysg_main.CPS2_VARIANT_SHEET).write_bytes(b"new")
            published = root / "output" / "19xx" / "sprites"
            published.mkdir(parents=True)
            for page in range(3):
                (published / f"sheet_sprites_grouped_variants_{page:03d}.png").write_bytes(b"old")
            (published / "sheet_sprites_grouped.png").write_bytes(b"stale single sheet")
            (published / "sheet_sprites_level3.png").write_bytes(b"stale level sheet")
            (published / "audio_notes.txt").write_bytes(b"kept")
            (published / "sheet_sprites_rom_004.png").write_bytes(b"stale ROM page")
            (published / "level2").mkdir()
            (published / "level2" / "sheet_sprites.png").write_bytes(b"stale")
            (published / "level2" / "sheet_scroll3_variants.png").write_bytes(b"stale")
            (published / "level5").mkdir()
            (published / "level5" / "sheet_sprites.png").write_bytes(b"stale")
            (published / "level5" / "notes.txt").write_bytes(b"kept")
            session = SimpleNamespace(
                path=Path("sessions") / "19xx_play_test",
                manifest={"setname": "19xx"},
            )

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.publish_cps2_sheets(output, session, [pysg_main.CPS2_VARIANT_SHEET])

            self.assertEqual(
                sorted(path.name for path in published.iterdir()),
                ["audio_notes.txt", "level5", pysg_main.CPS2_VARIANT_SHEET],
            )
            self.assertEqual([path.name for path in (published / "level5").iterdir()], ["notes.txt"])
            self.assertEqual((published / pysg_main.CPS2_VARIANT_SHEET).read_bytes(), b"new")

    @staticmethod
    def _write_cps2_session(path: Path, palettes: list[int], frame_palettes: list[int], setname="19xx",
                            gfx_fill=0x11, codes: list[int] | None = None, levels: list[int] | None = None,
                            share_every: int = 0, share_phase: int = 1):
        """Minimal on-disk CPS-2 session: two 16x16 tiles, one sprite entry per frame.

        `codes`: sprite code per frame (default 1); `levels`: stored level byte per frame (adds a 'level' read)."""
        import json

        path.mkdir(parents=True)
        (path / "regions").mkdir()
        np.full(2 * 128, gfx_fill, dtype=np.uint8).tofile(path / "regions" / "gfx.bin")
        entries = 512
        table = np.zeros((len(palettes), entries), dtype="<u4")
        for index, colour in enumerate(palettes):
            table[index, :] = colour
        table.tofile(path / "palettes.bin")
        frames = len(frame_palettes)
        objram = np.zeros((frames, capcom_cps2.OBJECT_RAM_SIZE), dtype=np.uint8)
        for frame in range(frames):
            code = codes[frame] if codes else 0x0001
            objram[frame].view(">u2")[:8] = (0x0040, 0x0010, code, 0x0003, 0, 0x8000, 0, 0)
        # No bank watch in this fixture, so both banks are scanned: keep the second one empty.
        empty = np.zeros_like(objram)
        empty[:, 2:4] = (0x80, 0x00)
        if share_every:
            saved = [frame - 1 for frame in range(share_phase, frames + 1, share_every)]
            objram, empty = objram[saved], empty[saved]
        objram.tofile(path / "share_objram1.bin")
        empty.tofile(path / "share_objram2.bin")
        manifest = {
            "schema": 1,
            "setname": setname,
            "mame_version": "0.282",
            "frames": frames,
            "screen": {"width": 384, "height": 224},
            "palette_entries": entries,
            "regions": [{"tag": ":gfx", "file": "regions/gfx.bin", "size": 256}],
            "frame_shares": [
                {"tag": ":objram1", "file": "share_objram1.bin", "size": capcom_cps2.OBJECT_RAM_SIZE},
                {"tag": ":objram2", "file": "share_objram2.bin", "size": capcom_cps2.OBJECT_RAM_SIZE},
            ],
        }
        if share_every:
            for share in manifest["frame_shares"]:
                share.update(every=share_every, phase=share_phase)
        if levels is not None:
            np.asarray(levels, dtype=np.uint8).tofile(path / "read_level.bin")
            manifest["frame_reads"] = [
                {"tag": "level", "cpu": ":maincpu", "start": 0xFF4DD4, "size": 1, "file": "read_level.bin"}
            ]
        (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (path / "frames.jsonl").write_text(
            "".join(json.dumps({"frame": i + 1, "pal": pal}) + "\n" for i, pal in enumerate(frame_palettes)),
            encoding="utf-8",
        )

    def test_merge_session_palettes_numbers_distinct_palettes_across_sessions(self):
        first = SimpleNamespace(path=Path("a"), palettes=np.array([[1, 1], [2, 2]], dtype=np.uint32))
        second = SimpleNamespace(path=Path("b"), palettes=np.array([[2, 2], [3, 3]], dtype=np.uint32))

        table, maps, origins = pysg_main.merge_session_palettes([first, second])

        np.testing.assert_array_equal(table, [[1, 1], [2, 2], [3, 3]])
        self.assertEqual(maps, [{0: 0, 1: 1}, {0: 1, 1: 2}])
        self.assertEqual(
            origins,
            [
                {"session": "a", "palette_id": 0},
                {"session": "a", "palette_id": 1},
                {"session": "b", "palette_id": 1},
            ],
        )

    def test_cps2_combined_output_folder_ignores_session_order(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = SimpleNamespace(path=Path("sessions") / "19xx_a", manifest={"setname": "19xx"})
            second = SimpleNamespace(path=Path("sessions") / "19xx_b", manifest={"setname": "19xx"})

            with patch.object(pysg_main, "ROOT", root):
                forward = pysg_main.cps2_out_dir(SimpleNamespace(out=None), [first, second])
                backward = pysg_main.cps2_out_dir(SimpleNamespace(out=None), [second, first])

            self.assertEqual(forward, backward)
            self.assertEqual(forward.parent, root / "output" / "19xx" / "sprites" / "work")
            self.assertTrue(forward.name.startswith("combined_"))

    def test_cps2_command_merges_sessions_and_shared_palettes(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "sessions" / "19xx_first"
            second = root / "sessions" / "19xx_second"
            self._write_cps2_session(first, [0xff000010, 0xff000020], [0, 0, 1])
            self._write_cps2_session(second, [0xff000020, 0xff000030], [0, 1])
            output = root / "out"

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.main(["cps2", str(first), str(second), "--sample-every", "1", "--out", str(output)])

            report = json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertNotIn("session", report)
            self.assertEqual([entry["session"] for entry in report["sessions"]], ["19xx_first", "19xx_second"])
            self.assertEqual(report["frames"], 5)
            self.assertEqual(report["sampled_frames"], 5)
            self.assertEqual(report["palette_versions"], 3)
            # --out alone never publishes into the project output (it replaced a game's published sheets)
            self.assertFalse((root / "output").exists())
            self.assertEqual(report["palette_version_origins_file"], pysg_main.CPS2_PALETTE_ORIGINS)
            origins = pysg_main.load_cps2_palette_origins(output / pysg_main.CPS2_PALETTE_ORIGINS)
            self.assertEqual(len(origins), 3)
            self.assertEqual(origins[0], {"session": "19xx_first", "palette_id": 0})
            self.assertEqual(origins[2], {"session": "19xx_second", "palette_id": 1})
            # per-element tables are not written: the report is a summary
            for key in ("palette_version_origins", "palette_version_frames", "observed_color_groups",
                        "observed_palette_usage"):
                self.assertNotIn(key, report)
            self.assertFalse(any(output.glob("cps2_palette_usage*")))
            self.assertEqual(report["observed_object_samples"], 5)
            self.assertEqual(report["patterns_with_palette_variants"], 1)
            self.assertEqual(report["observed_object_visual_variants"], 3)
            self.assertTrue((output / pysg_main.CPS2_VARIANT_SHEET).is_file())
            self.assertEqual(report["tilemaps"]["status"], "no_gfxram_samples")
            self.assertEqual(report["tilemap_sheets"], [])
            self.assertFalse(any(output.glob("sheet_scroll*.png")))
            from pysg.session_processing import report_session_names

            self.assertEqual(report_session_names(report), ["19xx_first", "19xx_second"])

    def test_cps2_command_splits_sheets_by_lowest_level_of_each_pattern(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "sessions" / "19xx_levels"
            # code 1 seen in levels 3, 1 and 2 -> level 1; code 0 seen only in level 2
            self._write_cps2_session(
                session, [0xff000010], [0, 0, 0, 0], codes=[1, 1, 0, 1], levels=[2, 0, 1, 1]
            )
            output = root / "out"

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.main([
                    "cps2", str(session), "--sample-every", "1", "--out", str(output), "--level-read", "level",
                ])

            report = json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["level_read"], "level")
            self.assertEqual(
                {label: entry["patterns"] for label, entry in report["levels"].items()},
                {"level1": 1, "level2": 1},
            )
            self.assertEqual(
                report["grouped_sheets"], ["level1/sheet_sprites.png", "level2/sheet_sprites.png"]
            )
            self.assertTrue((output / "level1" / "sheet_sprites.png").is_file())
            self.assertEqual(report["levels"]["level2"]["sheets"], ["level2/sheet_sprites.png"])
            self.assertFalse((output / "sheet_sprites_grouped.png").exists())
            self.assertTrue(report["sessions"][0]["level_read"])

    def test_sparse_share_frames_map_frame_indexes_to_saved_rows(self):
        from pysg.session import SparseShareFrames, share_has_frame

        rows = np.arange(3 * 2, dtype=np.uint8).reshape(3, 2)
        share = SparseShareFrames(rows, every=5, phase=3, nframes=14)

        self.assertEqual(len(share), 14)
        self.assertEqual(list(share.frame_indexes()), [2, 7, 12])
        np.testing.assert_array_equal(share[7], [2, 3])
        self.assertTrue(share_has_frame(share, 12))
        self.assertFalse(share_has_frame(share, 3))
        self.assertFalse(share_has_frame(share, 17))  # beyond the saved rows
        with self.assertRaises(KeyError):
            share[3]
        self.assertTrue(share_has_frame(np.zeros((4, 2)), 3))
        self.assertFalse(share_has_frame(np.zeros((4, 2)), 4))
        # phase 0 (capture.ps1 -SharePhase 0): the plugin counts frames from 1, so the first saved frame is `every`
        dense = SparseShareFrames(rows, every=1, phase=0, nframes=3)
        self.assertEqual(list(dense.frame_indexes()), [0, 1, 2])
        self.assertEqual(list(SparseShareFrames(rows, every=5, phase=0, nframes=15).frame_indexes()), [4, 9, 14])

    def test_cps2_command_reads_sparse_object_ram(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "sessions" / "19xx_sparse"
            # 6 frames, object RAM saved at frames 1, 3, 5 only
            self._write_cps2_session(session, [0xff000010], [0] * 6, share_every=2, share_phase=1)
            from pysg.session import SparseShareFrames

            self.assertIsInstance(Session.load(session).share_frames(":objram1"), SparseShareFrames)
            output = root / "out"

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.main(["cps2", str(session), "--sample-every", "1", "--out", str(output)])
                pysg_main.main(["cps2", str(session), "--sample-every", "4", "--out", str(root / "out4")])

            report = json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["sampled_frames"], 3)
            self.assertEqual(report["observed_object_samples"], 3)
            every_fourth = json.loads((root / "out4" / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertEqual(every_fourth["sampled_frames"], 2)  # saved frames 1 and 5

    def test_cps2_command_names_level_folders_from_level_name(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "sessions" / "gigawing_test"
            # stored level 7 = gigawing "demo stage" (tutorial) -> level 8
            self._write_cps2_session(session, [0xff000010], [0, 0], codes=[1, 0], levels=[7, 0], setname="gigawing")
            output = root / "out"
            (output / "tutorial").mkdir(parents=True)
            (output / "tutorial" / "sheet_sprites_old.png").write_bytes(b"stale")
            (output / "work").mkdir()
            (output / "work" / "sheet_sprites_keep.png").write_bytes(b"work")

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.main([
                    "cps2", str(session), "--sample-every", "1", "--out", str(output),
                    "--level-read", "level", "--level-name", "8=tutorial",
                ])

            report = json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(report["levels"]), ["level1", "tutorial"])
            self.assertTrue((output / "tutorial" / "sheet_sprites.png").is_file())
            self.assertFalse((output / "tutorial" / "sheet_sprites_old.png").exists())
            self.assertTrue((output / "work" / "sheet_sprites_keep.png").is_file())
            with self.assertRaises(SystemExit):
                pysg_main.main(["cps2", str(session), "--out", str(output), "--level-name", "x=../bad"])

    def test_cps2_command_without_level_read_keeps_single_sheets(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "sessions" / "19xx_nolevels"
            self._write_cps2_session(session, [0xff000010], [0, 0])
            output = root / "out"

            with patch.object(pysg_main, "ROOT", root):
                pysg_main.main([
                    "cps2", str(session), "--sample-every", "1", "--out", str(output), "--level-read", "level",
                ])

            report = json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertIsNone(report["level_read"])
            self.assertIsNone(report["levels"])
            self.assertEqual(report["grouped_sheets"], ["sheet_sprites_grouped.png"])

    def test_cps2_command_ignores_briefly_active_palettes_for_variants(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "sessions" / "19xx_fade"
            # Palette 0 active for 4 frames, palette 1 (a fade step) for 1 frame.
            self._write_cps2_session(session, [0xff000010, 0xff000020], [0, 0, 1, 0, 0])

            def run(min_frames, name):
                output = root / name
                with patch.object(pysg_main, "ROOT", root):
                    pysg_main.main([
                        "cps2", str(session), "--sample-every", "1", "--out", str(output),
                        "--min-palette-frames", str(min_frames),
                    ])
                return json.loads((output / "cps2_report.json").read_text(encoding="utf-8"))

            unfiltered = run(0, "unfiltered")
            filtered = run(2, "filtered")

            self.assertEqual(unfiltered["patterns_with_palette_variants"], 1)
            self.assertEqual(filtered["patterns_with_palette_variants"], 0)
            self.assertEqual(filtered["stable_palette_versions"], ["P0"])
            self.assertEqual(run(1, "all_stable")["stable_palette_versions"], ["P0", "P1"])   # P1: 1 frame
            self.assertIsNone(unfiltered["stable_palette_versions"])

    def test_cps2_command_publishes_under_output_root_and_reports_validation(self):
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "sessions" / "19xx_first"
            second = root / "sessions" / "19xx_second"
            self._write_cps2_session(first, [0xff000010], [0, 0])
            self._write_cps2_session(second, [0xff000020], [0])
            output_root = root / "chosen_output"

            with patch.object(pysg_main, "ROOT", root / "project"):
                pysg_main.main([
                    "cps2", str(first), str(second), "--sample-every", "1",
                    "--output-root", str(output_root), "--validate",
                ])

            published = output_root / "19xx" / "sprites"
            report = json.loads((published / "cps2_report.json").read_text(encoding="utf-8"))
            self.assertTrue((published / "sheet_sprites_grouped.png").is_file())
            self.assertEqual(report["rom_sheets"], ["sheet_sprites_rom_000.png"])
            self.assertFalse((published / "sheet_sprites_rom_000.png").exists())  # ROM pages stay in work
            self.assertEqual(report["rom_tile_coverage"], {"observed": 1, "nonempty": 2, "pct": 50.0})
            work = list((published / "work").iterdir())
            self.assertTrue((work[0] / "sheet_sprites_rom_000.png").is_file())
            self.assertEqual(len(work), 1)
            self.assertTrue(work[0].name.startswith("combined_"))
            self.assertTrue((work[0] / "cps2_report.json").is_file())
            self.assertFalse((root / "project").exists())
            self.assertEqual(
                report["scene_validation"],
                {
                    "19xx_first": {"status": "unavailable", "reason": "no_gfxram_samples"},
                    "19xx_second": {"status": "unavailable", "reason": "no_gfxram_samples"},
                },
            )

    def test_cps2_command_rejects_sessions_of_different_games(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "19xx_first"
            other = root / "sfa_other"
            self._write_cps2_session(first, [0xff000010], [0])
            self._write_cps2_session(other, [0xff000010], [0], setname="sfa")

            with self.assertRaisesRegex(SystemExit, "setname"):
                pysg_main.load_cps2_sessions([str(first), str(other)])

    def test_cps2_command_rejects_sessions_with_different_graphics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "19xx_first"
            other = root / "19xx_other"
            self._write_cps2_session(first, [0xff000010], [0])
            self._write_cps2_session(other, [0xff000010], [0], gfx_fill=0x22)

            with self.assertRaisesRegex(SystemExit, "gfx"):
                pysg_main.load_cps2_sessions([str(first), str(other)])

    def test_variable_cells_use_sprite_dimensions_per_row(self):
        sheet = render_sheet(
            Sheet(
                [
                    Panel(
                        [
                            Cell(np.ones((16, 16), dtype=np.uint32)),
                            Cell(np.ones((80, 128), dtype=np.uint32)),
                        ],
                        cols=2,
                        cell_w=128,
                        cell_h=80,
                        row_labels=["0"],
                        variable_cells=True,
                    )
                ],
                scale=1,
            )
        )

        self.assertEqual(sheet.size, (163, 81))

    def test_cps2_validation_places_sprites_at_screen_origin(self):
        decoded = np.ones((1, 16, 16), dtype=np.uint8)
        palette = np.zeros(32, dtype=np.uint32)
        palette[1] = 0xFF123456
        sprite = Cps2Sprite(
            x=0x40,
            y=0x10,
            width=1,
            height=1,
            color_group=0,
            flip_x=False,
            flip_y=False,
            priority=0,
            tile_codes=(0,),
        )

        image = pysg_main.compose_cps2_sprites(
            [sprite],
            decoded,
            palette,
            width=384,
            height=224,
        )

        self.assertEqual(int(image[0, 0]), 0xFF123456)
        self.assertEqual(int((image != 0).sum()), 16 * 16)
        self.assertEqual(int(image[16, 64]), 0)

    def test_sprite_tiles_wrap_vertically_per_tile_like_mame(self):
        # Entry 20 of the 19xx frame 3298 object RAM: a 4x6 block starting at y=0x3e5.
        ram = np.zeros(capcom_cps2.OBJECT_RAM_SIZE, dtype=np.uint8)
        ram.view(">u2")[:8] = (0x8171, 0x23e5, 0xf5c3, 0x5316, 0, 0x8000, 0, 0)
        output = np.zeros(12, dtype=np.uint8)
        output.view(">u2")[4:6] = (0x40, 0x10)

        sprite = capcom_cps2.iter_sprite_objects(ram, output)[0]
        positions = capcom_cps2.sprite_tile_positions(sprite)

        self.assertEqual((sprite.width, sprite.height), (4, 6))
        rows = sorted({y for _, _, y in positions})
        self.assertEqual(rows, [-11, 5, 21, 37, 0x3e5 - 0x10, 0x3f5 - 0x10])
        self.assertIn((0x1f5e3, 0x171 - 0x40, -11), positions)

    def test_sprite_tiles_wrap_horizontally_per_tile_like_mame(self):
        sprite = Cps2Sprite(
            x=0x3c0,
            y=0x10,
            width=9,
            height=1,
            color_group=0,
            flip_x=False,
            flip_y=False,
            priority=0,
            tile_codes=tuple(range(9)),
        )

        positions = capcom_cps2.sprite_tile_positions(sprite)

        self.assertEqual(positions[3], (3, 0x3f0 - 0x40, 0))
        self.assertEqual(positions[4], (4, -0x40, 0))
        self.assertEqual(positions[8], (8, 0, 0))

    def test_compositors_draw_wrapped_sprite_rows_at_top_of_screen(self):
        decoded = np.ones((2, 16, 16), dtype=np.uint8)
        palette = np.zeros(0x800, dtype=np.uint32)
        palette[1] = 0xff123456
        sprite = Cps2Sprite(
            x=0x40,
            y=0x3f8,
            width=1,
            height=2,
            color_group=0,
            flip_x=False,
            flip_y=False,
            priority=4,
            tile_codes=(0, 1),
        )

        sprites_only = pysg_main.compose_cps2_sprites([sprite], decoded, palette, width=16, height=32)
        scene = pysg_main.compose_cps2_scene(
            {},
            [sprite],
            decoded,
            palette,
            layer_control=0x12ce,
            sprite_priority=0x2370,
            width=16,
            height=32,
        )

        # Second tile wraps to sy = 0x008: screen rows 0..7 are its last 8 rows.
        for image in (sprites_only, scene):
            self.assertTrue(np.all(image[:8] == 0xff123456))
            self.assertFalse(np.any(image[8:] == 0xff123456))

    def test_session_loads_sparse_share_frames(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_path = root / "sampled_share_gfxram.bin"
            data_path.write_bytes(bytes((1, 2, 3, 4, 5, 6)))
            session = Session(
                path=root,
                manifest={
                    "sampled_frame_shares": [
                        {
                            "tag": ":gfxram",
                            "file": data_path.name,
                            "size": 3,
                            "frames": [298, 598],
                        }
                    ]
                },
                frames=[],
                palettes=np.zeros((0, 0), dtype=np.uint32),
            )

            frame_numbers, samples = session.sampled_share_frames(":gfxram")

            np.testing.assert_array_equal(frame_numbers, (298, 598))
            np.testing.assert_array_equal(samples, ((1, 2, 3), (4, 5, 6)))
            samples._mmap.close()


if __name__ == "__main__":
    unittest.main()
