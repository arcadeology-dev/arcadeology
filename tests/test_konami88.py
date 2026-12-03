import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import unittest

import numpy as np

from pysg.boards import konami88
from pysg.gfx import element_count


class Konami88LayoutTests(unittest.TestCase):
    def test_graphics_layouts_match_mame_region_sizes(self):
        self.assertEqual(element_count(konami88.TILE_LAYOUT, 0x80000), 0x4000)
        self.assertEqual(element_count(konami88.SPRITE_LAYOUT, 0x100000), 0x2000)
        self.assertEqual(element_count(konami88.ZOOM_LAYOUT, 0x40000), 0x800)

    def test_tilemap_decoding_applies_character_banks_and_palette_base(self):
        ram = np.zeros(0x3800, dtype=np.uint8)
        ram[0x1c00] = 0x40
        ram[0x1f00] = 0xc0
        ram[0] = 0xac
        ram[0x2000] = 0x34

        codes, colors = konami88.decode_tile_ram(ram, 0)

        self.assertEqual(int(codes[0]), 0x3c34)
        self.assertEqual(int(colors[0]), 74)

    def test_large_sprite_entries_expand_to_hardware_tile_order(self):
        ram = np.zeros(0x400, dtype=np.uint8)
        ram[:8] = (0x80, 0x60, 0x23, 0x0b, 0, 0, 0, 0)

        entries = konami88.sprite_codes_and_color(ram)

        self.assertEqual(entries, [(0x20, 43), (0x21, 43), (0x22, 43), (0x23, 43)])

    def test_zoom_tilemap_decoding_uses_attribute_code_and_palette_bits(self):
        ram = np.zeros(0x800, dtype=np.uint8)
        ram[0] = 0x12
        ram[0x400] = 0xc7

        codes, colors = konami88.decode_zoom_ram(ram)

        self.assertEqual(int(codes[0]), 0x712)
        self.assertEqual(int(colors[0]), 56)


if __name__ == "__main__":
    unittest.main()
