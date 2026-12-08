import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from pysg import __main__ as pysg_main
from pysg.layout import Cell, Panel, Sheet, render_sheet, split_sheet_pages


def _tall_sheet(rows: int, row_height: int = 100, captions: bool = False) -> Sheet:
    cells = [
        Cell(np.ones((row_height, 16), dtype=np.uint32), caption="c1 P0" if captions else None)
        for _ in range(rows)
    ]
    panel = Panel(
        cells, 1, 16, 16, title="19XX level 1", row_labels=[f"{row:04X}" for row in range(rows)],
        variable_cells=True,
    )
    return Sheet([panel], legend=["line 1", "line 2"], scale=1)


class SheetPagingTests(unittest.TestCase):
    def test_sheet_that_fits_stays_a_single_page(self):
        sheet = _tall_sheet(10)

        self.assertEqual(split_sheet_pages(sheet, max_height=2000), [sheet])

    def test_tall_sheet_is_split_at_row_boundaries_within_the_limit(self):
        sheet = _tall_sheet(50, captions=True)

        pages = split_sheet_pages(sheet, max_height=1500)

        self.assertGreater(len(pages), 1)
        labels = [label for page in pages for label in page.panels[0].row_labels]
        self.assertEqual(labels, [f"{row:04X}" for row in range(50)])  # every row once, in order
        self.assertEqual(sum(len(page.panels[0].cells) for page in pages), 50)
        for number, page in enumerate(pages, start=1):
            self.assertEqual(page.legend, ["line 1", "line 2"])
            self.assertTrue(page.panels[0].title.endswith(f"(page {number}/{len(pages)})"))
            self.assertLessEqual(render_sheet(page).size[1], 1500)

    def test_wide_sheet_is_split_by_area_and_every_page_stays_within_it(self):
        # rows 2000 px wide and 100 px tall: 40 rows fit the height limit but not 1 M pixels
        cells = [Cell(np.ones((100, 2000), dtype=np.uint32)) for _ in range(40)]
        sheet = Sheet([Panel(cells, 1, 16, 16, title="wide", row_labels=[f"{r:04X}" for r in range(40)],
                             variable_cells=True)], legend=["line"], scale=1)

        pages = split_sheet_pages(sheet, max_height=32768, max_pixels=1_000_000)

        self.assertGreater(len(pages), 1)
        self.assertEqual(sum(len(page.panels[0].cells) for page in pages), 40)
        for page in pages:
            image = render_sheet(page)
            self.assertLessEqual(image.width * image.height, 1_000_000)

    def test_variant_rows_without_empty_cells(self):
        image = np.full((16, 16), 0xFFFF0000, dtype=np.uint32)
        for variable in (True, False):
            cells = [Cell(image), Cell(image), Cell(image), Cell(image), Cell(None), Cell(None)]
            shown = render_sheet(Sheet([Panel(cells, 3, 16, 16, row_labels=["0", "1"], variable_cells=variable,
                                              hide_empty=True)], scale=1))
            padded = render_sheet(Sheet([Panel(cells, 3, 16, 16, row_labels=["0", "1"], variable_cells=variable)],
                                        scale=1))
            pixels, before = np.asarray(shown), np.asarray(padded)
            # second row: one red cell, then nothing (no grid boxes) where the empty cells were
            row = pixels[pixels.shape[0] - 8]
            red = (row[:, 0] == 255) & (row[:, 1] == 0) & (row[:, 3] == 255)
            last_red = int(np.nonzero(red)[0].max())
            self.assertFalse((row[last_red + 2:, 3] > 0).any(), f"variable={variable}")
            self.assertTrue((before[before.shape[0] - 8][last_red + 2:, 3] > 0).any())

    def test_fixed_grid_panels_are_split_too(self):
        cells = [Cell(np.ones((16, 16), dtype=np.uint32)) for _ in range(64 * 40)]
        panel = Panel(cells, 64, 16, 16, title="ROM", row_labels=[str(row) for row in range(40)])
        pages = split_sheet_pages(Sheet([panel], scale=2), max_height=400)

        self.assertGreater(len(pages), 1)
        for page in pages:
            self.assertEqual(len(page.panels[0].cells) % 64, 0)
            self.assertLessEqual(render_sheet(page).size[1], 400)

    def test_save_sheet_pages_names_pages_only_when_split(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            (output / "level1").mkdir()

            single = pysg_main.save_sheet_pages(_tall_sheet(3), output, "level1/sheet_sprites.png")
            paged_sheet = _tall_sheet(400)  # 400 rows x 101 px > 32,768: two pages
            paged = pysg_main.save_sheet_pages(paged_sheet, output, "level1/sheet_sprites_variants.png")

            self.assertEqual(single, ["level1/sheet_sprites.png"])
            self.assertEqual(paged[0], "level1/sheet_sprites_variants_001.png")
            self.assertEqual(len(paged), len(split_sheet_pages(paged_sheet)))
            for name in single + paged:
                self.assertTrue((output / name).is_file())
                self.assertLessEqual(Image.open(output / name).size[1], 32768)


if __name__ == "__main__":
    unittest.main()
