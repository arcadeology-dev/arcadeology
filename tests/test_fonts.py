import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from pysg import fonts

WHITE = np.array([0] + [0xFFFFFFFF] * 15, np.uint32)


def letter(char: str) -> np.ndarray:
    """An 8x8 pixel character drawn from a typeface the references do not use: pen 1 on transparent pen 0."""
    try:
        face = ImageFont.truetype("consola.ttf", 9)
    except OSError:
        face = ImageFont.load_default(size=9)
    picture = Image.new("L", (8, 8), 0)
    ImageDraw.Draw(picture).text((1, -1), char, fill=255, font=face)
    return (np.asarray(picture) > 100).astype(np.uint8)


def usage_with(sets: list[fonts.GlyphSet], seen: dict[str, list[int]]) -> fonts.FontUsage:
    key = WHITE.tobytes()
    counts = {glyph_set.name: Counter({(code, key): 10 for code in seen.get(glyph_set.name, [])}) for glyph_set in sets}
    return fonts.FontUsage("neogeo", sets, counts, {key: WHITE}, samples=10)


def ascii_set(name: str = "fix") -> fonts.GlyphSet:
    pixels = np.zeros((512, 8, 8), np.uint8)
    for char in fonts.LETTERS + fonts.DIGITS + "!?":
        pixels[ord(char)] = letter(char)
    return fonts.GlyphSet(name, pixels, 0)


class FontSearchTest(unittest.TestCase):
    def test_ascii_font_found_with_its_digits(self):
        usage = usage_with([ascii_set()], {"fix": [ord(char) for char in "SCORE0123"]})
        found = fonts.find_fonts(usage)
        self.assertEqual(len(found), 1)
        font = found[0]
        self.assertEqual((font.layout, font.letters, font.digits, font.ascii), ("8x8", 0x41, 0x30, True))
        self.assertEqual(font.characters["Q"], ord("Q"))
        self.assertEqual(font.characters["?"], ord("?"))
        self.assertIn(" ", font.characters)

    def test_no_font_when_the_game_draws_none_of_its_letters(self):
        usage = usage_with([ascii_set()], {"fix": [ord("1"), ord("2")]})
        self.assertEqual(fonts.find_fonts(usage), [])

    def test_large_font_in_its_own_order(self):
        # 16x16 characters, 8 a row of 16 codes, a row of characters every other row of codes, A from code 0x40
        pixels = np.zeros((512, 8, 8), np.uint8)
        for number, char in enumerate(fonts.LETTERS):
            big = np.kron(letter(char), np.ones((2, 2), np.uint8))
            code = 0x40 + number % 8 * 2 + number // 8 * 32
            pixels[code], pixels[code + 1] = big[:8, :8], big[:8, 8:]
            pixels[code + 16], pixels[code + 17] = big[8:, :8], big[8:, 8:]
        usage = usage_with([fonts.GlyphSet("fix", pixels, 0)], {"fix": [0x40, 0x42, 0x44, 0x46]})
        found = fonts.find_fonts(usage)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].layout, found[0].letters, found[0].ascii), ("16x16", 0x40, False))
        self.assertEqual(found[0].characters["J"], 0x40 + 1 * 2 + 1 * 32)

    def test_the_same_font_in_both_halves_is_kept_once(self):
        usage = usage_with([ascii_set("left"), ascii_set("right")],
                           {"left": [ord(char) for char in "GAME"], "right": [ord(char) for char in "OVER"]})
        self.assertEqual(len(fonts.find_fonts(usage)), 1)


class RepairTest(unittest.TestCase):
    def test_letter_of_a_table_with_a_gap_is_found_a_few_codes_away(self):
        size = 64
        likeness = {char: np.zeros(size) for char in fonts.LETTERS}
        likeness["A"][3] = 0.9                    # the A sits four codes before its place in the table
        for number, char in enumerate(fonts.LETTERS[1:], start=1):
            likeness[char][6 + number] = 0.8
        likeness["W"][6 + 22] = 0.3               # an odd W with no better match nearby: it stays
        features = lambda char: likeness.get(char, np.zeros(size))
        font = fonts.Font("set", 6, 0.8, 5)
        font.characters = {char: 6 + number for number, char in enumerate(fonts.LETTERS)}
        fonts._repair_letters(font, features, np.zeros(size, bool))
        self.assertEqual(font.characters["A"], 3)
        self.assertEqual(font.characters["W"], 28)
        self.assertEqual(font.characters["B"], 7)


class InkTest(unittest.TestCase):
    def test_drop_shadow_is_not_part_of_the_shape(self):
        pens = np.zeros((8, 8), np.uint8)
        pens[1:6, 2] = 2
        pens[2:7, 3] = 1                 # the same stroke one pixel lower and to the right, in a dark pen
        mask = fonts.ink(pens, 0)
        self.assertTrue(mask[1:6, 2].all())
        self.assertFalse(mask[:, 3].any())

    def test_box_behind_the_letter_is_background(self):
        pens = np.full((8, 8), 3, np.uint8)
        pens[1:7, 3:5] = 1
        self.assertEqual(fonts.background_pen(pens, 15), 3)
        self.assertEqual(int(fonts.ink(pens, 15).sum()), 12)


    def test_dark_outline_is_not_part_of_the_shape(self):
        rows = ("00333330",
                "00311130",
                "00331330",
                "00031300",
                "00031300",
                "00331330",
                "00311130",
                "00333330")
        pens = np.array([[int(c) for c in row] for row in rows])
        mask = fonts.ink(pens, 0)
        self.assertEqual(int(mask.sum()), int((pens == 1).sum()))
        self.assertFalse(mask[pens == 3].any())

    def test_square_a_of_pixel_fonts_is_an_a(self):
        rows = (".####.",
                "#....#",
                "#....#",
                "######",
                "#....#",
                "#....#")
        vector = fonts.shape(np.array([[c == "#" for c in row] for row in rows]))
        best = max(fonts.LETTERS, key=lambda char: float((fonts.reference_shapes()[char] @ vector).max()))
        self.assertEqual(best, "A")


class OutputTest(unittest.TestCase):
    def test_font_files_and_bmfont_description(self):
        usage = usage_with([ascii_set()], {"fix": [ord(char) for char in "HISCORE"]})
        found = fonts.find_fonts(usage)
        with tempfile.TemporaryDirectory() as folder:
            report = fonts.write_fonts(usage, found, Path(folder), "test", 2)
            for name in ("sheet_text_layer.png", "font1.png", "font1.fnt", "font1_preview.png"):
                self.assertTrue((Path(folder) / name).is_file(), name)
            text = (Path(folder) / "font1.fnt").read_text(encoding="utf-8")
            with Image.open(Path(folder) / "font1.png") as atlas:
                size = atlas.size
        self.assertEqual(size, (128, 48))
        self.assertIn('page id=0 file="font1.png"', text)
        self.assertIn("char id=65 x=8 y=16 width=8 height=8", text)
        self.assertEqual(report["fonts"][0]["characters"], len(found[0].characters))
        self.assertTrue(report["fonts"][0]["ascii"])


if __name__ == "__main__":
    unittest.main()
