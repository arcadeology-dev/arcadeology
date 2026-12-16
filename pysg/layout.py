"""Impaginazione a griglia in stile visualizzatore F4 di MAME: ogni elemento in una cella separata da linee,
intestazioni di colonna (esadecimali) e di riga (codice del primo elemento), titolo, legenda e striscia di palette.
Le celle restano trasparenti (alpha reale); solo griglia, intestazioni e didascalie sono opache."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .render import argb_to_image

BG = (20, 20, 42, 255)          # fondo delle bande di intestazione
GRID = (80, 80, 110, 255)       # linee della griglia
TEXT = (230, 230, 240, 255)
DIM = (150, 150, 170, 255)
HIGHLIGHT = (230, 30, 30, 255)  # cornice rossa per celle evidenziate (es. colore ignoto)
MANUAL = (255, 150, 0, 255)     # orange frame: colour assigned by hand (palette hints file), not verified in game


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                       # Pillow vecchio senza dimensione
        return ImageFont.load_default()


@dataclass
class Cell:
    img: np.ndarray | None              # (h, w) uint32 ARGB, None = cella vuota
    border: tuple | None = None         # colore cornice (default GRID)
    caption: str | None = None          # testo sotto la cella
    ref: int | None = None              # what the cell shows, for the caller (see `places` in render_sheet)


@dataclass
class Panel:
    cells: list                          # lista di Cell, riga per riga
    cols: int
    cell_w: int
    cell_h: int
    title: str = ""
    col_labels: list | None = None       # default: indici esadecimali
    row_labels: list | None = None       # una per riga
    swatch: list | None = None           # colori ARGB da mostrare sotto il titolo
    swatch_labels: bool = True
    variable_cells: bool = False
    hide_empty: bool = False             # empty cells (None) left blank, without grid: variant rows of any length


@dataclass
class Sheet:
    panels: list
    legend: list = field(default_factory=list)   # righe di testo in testa al foglio
    scale: int = 2
    gap: int = 16


def _text_w(draw, s, font):
    l, t, r, b = draw.textbbox((0, 0), s, font=font)
    return r - l


def _render_variable_panel(p: Panel, scale: int, places: list | None = None) -> Image.Image:
    font = _font(11)
    small = _font(9)
    rows = (len(p.cells) + p.cols - 1) // p.cols
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    has_cap = any(cell.caption for cell in p.cells)
    cap_h = 12 if has_cap else 0
    metrics = []
    for cell in p.cells:
        if cell.img is None and p.hide_empty:
            metrics.append((cell, 0, 0, 0, 0))
            continue
        if cell.img is None:
            img_w, img_h = p.cell_w * scale, p.cell_h * scale
        else:
            img_h, img_w = cell.img.shape
            img_w *= scale
            img_h *= scale
        cap_w = _text_w(tmp, cell.caption, small) + 4 if cell.caption else 0
        cell_w = max(img_w, cap_w)
        cell_h = img_h + (cap_h if cell.caption else 0)
        metrics.append((cell, cell_w, cell_h, img_w, img_h))

    cell_rows = [
        metrics[start:start + p.cols]
        for start in range(0, len(metrics), p.cols)
    ]
    row_heights = [max((item[2] for item in row), default=0) for row in cell_rows]
    row_widths = [sum(item[1] + 1 for item in row if item[1]) for row in cell_rows]
    row_labels = p.row_labels or [""] * rows
    left = max([_text_w(tmp, label, font) for label in row_labels] + [0]) + 10
    title_h = 18 if p.title else 0
    sw_h = 16 + (10 if p.swatch_labels else 0) if p.swatch else 0
    head_h = 14 if p.col_labels is not None else 0
    top = title_h + sw_h + head_h
    content_w = max(row_widths, default=0)
    width = left + content_w + 1
    width = max(width, left + _text_w(tmp, p.title, font) + 8 if p.title else width)
    height = top + sum(row_h + 1 for row_h in row_heights)
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    if top:
        draw.rectangle([0, 0, width - 1, top - 1], fill=BG)
    if left:
        draw.rectangle([0, top, left - 1, height - 1], fill=BG)
    if p.title:
        draw.text((left, 2), p.title, font=font, fill=TEXT)
    if p.swatch:
        sw = max(8, min(16, content_w // max(len(p.swatch), 1)))
        for index, color in enumerate(p.swatch):
            color = int(color)
            rgb = ((color >> 16) & 255, (color >> 8) & 255, color & 255, 255)
            x = left + index * sw
            draw.rectangle([x, title_h + 1, x + sw - 2, title_h + 13], fill=rgb, outline=GRID)
            if p.swatch_labels:
                draw.text((x + 1, title_h + 14), f"{index:X}", font=small, fill=DIM)
    if p.col_labels is not None and cell_rows:
        x = left
        for index, item in enumerate(cell_rows[0]):
            label = p.col_labels[index] if index < len(p.col_labels) else f"{index:X}"
            draw.text(
                (x + (item[1] - _text_w(tmp, label, small)) // 2, top - head_h + 1),
                label,
                font=small,
                fill=DIM,
            )
            x += item[1] + 1

    row_y = top
    for row_index, row in enumerate(cell_rows):
        row_h = row_heights[row_index]
        label = row_labels[row_index] if row_index < len(row_labels) else ""
        draw.text((4, row_y + (row_h - 11) // 2), label, font=font, fill=DIM)
        x = left
        for cell, cell_w, cell_h, img_w, img_h in row:
            cell_y = row_y + (row_h - cell_h) // 2
            if cell.img is not None:
                sprite = argb_to_image(cell.img)
                if scale != 1:
                    sprite = sprite.resize((sprite.width * scale, sprite.height * scale), Image.NEAREST)
                im.alpha_composite(sprite, (x + (cell_w - img_w) // 2, cell_y))
            if cell.caption:
                draw.rectangle(
                    [x, cell_y + img_h, x + cell_w - 1, cell_y + cell_h - 1],
                    fill=BG,
                )
                draw.text((x + 1, cell_y + img_h), cell.caption, font=small, fill=TEXT)
            if cell_w and row_h:
                draw.rectangle([x, row_y, x + cell_w - 1, row_y + row_h - 1], outline=GRID)
                if cell.border is not None:
                    draw.rectangle([x, row_y, x + cell_w - 1, row_y + row_h - 1], outline=cell.border)
            if places is not None and cell.ref is not None:
                places.append([x, row_y, cell_w, row_h, cell.ref])
            if cell_w:
                x += cell_w + 1
        row_y += row_h + 1
    return im


def render_panel(p: Panel, scale: int, places: list | None = None) -> Image.Image:
    if p.variable_cells:
        return _render_variable_panel(p, scale, places)

    font = _font(11)
    small = _font(9)
    rows = (len(p.cells) + p.cols - 1) // p.cols
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    img_w, ch = p.cell_w * scale, p.cell_h * scale
    has_cap = any(c.caption for c in p.cells)
    cap_h = 12 if has_cap else 0
    cap_w = max([_text_w(tmp, c.caption, small) + 4 for c in p.cells if c.caption] + [0])
    cw = max(img_w, cap_w)                     # la casella si allarga per contenere la didascalia
    pad_x = (cw - img_w) // 2
    pitch_x, pitch_y = cw + 1, ch + cap_h + 1
    row_labels = p.row_labels or [""] * rows
    left = max([_text_w(tmp, s, font) for s in row_labels] + [0]) + 10
    title_h = 18 if p.title else 0
    sw_h = 0
    if p.swatch:
        sw_h = 16 + (10 if p.swatch_labels else 0)
    head_h = 14
    top = title_h + sw_h + head_h
    W = left + p.cols * pitch_x + 1
    H = top + rows * pitch_y + 1
    W = max(W, left + _text_w(tmp, p.title, font) + 8 if p.title else W)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W - 1, top - 1], fill=BG)
    d.rectangle([0, top, left - 1, H - 1], fill=BG)
    if p.title:
        d.text((left, 2), p.title, font=font, fill=TEXT)
    if p.swatch:
        y0 = title_h
        sw = max(8, min(16, (p.cols * pitch_x) // max(len(p.swatch), 1)))
        for i, c in enumerate(p.swatch):
            c = int(c)
            rgb = ((c >> 16) & 255, (c >> 8) & 255, c & 255, 255)
            x0 = left + i * sw
            d.rectangle([x0, y0 + 1, x0 + sw - 2, y0 + 13], fill=rgb, outline=GRID)
            if p.swatch_labels:
                d.text((x0 + 1, y0 + 14), f"{i:X}", font=small, fill=DIM)
    col_labels = p.col_labels or [f"{i:X}" for i in range(p.cols)]
    for i, s in enumerate(col_labels[: p.cols]):
        x = left + i * pitch_x + (cw - _text_w(d, s, small)) // 2
        d.text((x, top - head_h + 1), s, font=small, fill=DIM)
    for r, s in enumerate(row_labels):
        d.text((4, top + r * pitch_y + (ch - 11) // 2), s, font=font, fill=DIM)
    # griglia
    if p.hide_empty:
        for i, cell in enumerate(p.cells):
            if cell.img is not None:
                r, c = divmod(i, p.cols)
                x0, y0 = left + c * pitch_x, top + r * pitch_y
                d.rectangle([x0, y0, x0 + pitch_x, y0 + pitch_y], outline=GRID)
    else:
        for c in range(p.cols + 1):
            x = left + c * pitch_x
            d.line([x, top, x, top + rows * pitch_y], fill=GRID)
        for r in range(rows + 1):
            y = top + r * pitch_y
            d.line([left, y, left + p.cols * pitch_x, y], fill=GRID)
    # celle
    for i, cell in enumerate(p.cells):
        r, c = divmod(i, p.cols)
        x0, y0 = left + c * pitch_x + 1, top + r * pitch_y + 1
        if cell.img is not None:
            t = argb_to_image(cell.img)
            if scale != 1:
                t = t.resize((t.width * scale, t.height * scale), Image.NEAREST)
            im.alpha_composite(t, (x0 + pad_x, y0))
        if cell.border is not None:
            d.rectangle([x0 - 1, y0 - 1, x0 + cw, y0 + ch], outline=cell.border)
        if cell.caption:
            d.rectangle([x0, y0 + ch, x0 + cw - 1, y0 + ch + cap_h - 1], fill=BG)
            d.text((x0 + 1, y0 + ch), cell.caption, font=small, fill=TEXT)
    return im


def render_sheet(sheet: Sheet, places: list | None = None) -> Image.Image:
    """`places` receives [x, y, width, height, ref] of the cells with a `ref` (variable cells only)."""
    panel_places = [[] for _ in sheet.panels]
    imgs = [render_panel(p, sheet.scale, found) for p, found in zip(sheet.panels, panel_places)]
    font = _font(11)
    leg_h = 14 * len(sheet.legend) + (6 if sheet.legend else 0)
    W = sum(i.width for i in imgs) + sheet.gap * (len(imgs) - 1)
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    W = max([W] + [_text_w(tmp, s, font) + 12 for s in sheet.legend])
    H = leg_h + max(i.height for i in imgs)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(out)
    if sheet.legend:
        d.rectangle([0, 0, W - 1, leg_h - 1], fill=BG)
        for k, s in enumerate(sheet.legend):
            d.text((6, 3 + 14 * k), s, font=font, fill=TEXT)
    x = 0
    for i, found in zip(imgs, panel_places):
        out.alpha_composite(i, (x, leg_h))
        if places is not None:
            places.extend([cell_x + x, cell_y + leg_h, *rest] for cell_x, cell_y, *rest in found)
        x += i.width + sheet.gap
    return out


MAX_SHEET_HEIGHT = 32768   # taller sheets are split into pages: many viewers fail or downscale beyond this
# and no page above this many pixels: Qt refuses to open images over 256 MB (RGBA) and a big page costs as much RAM
# in the viewer; 48 M pixels = 183 MB. A single row wider than the budget still makes its own page.
MAX_SHEET_PIXELS = 48_000_000


def _row_heights(p: Panel, scale: int) -> list[int]:
    """Rendered height of each grid row (including its 1-pixel grid line), as the renderers compute it."""
    has_cap = any(cell.caption for cell in p.cells)
    cap_h = 12 if has_cap else 0
    rows = [p.cells[start:start + p.cols] for start in range(0, len(p.cells), p.cols)]
    if not p.variable_cells:
        return [p.cell_h * scale + cap_h + 1 for _ in rows]
    heights = []
    for row in rows:
        row_h = 0
        for cell in row:
            img_h = (cell.img.shape[0] if cell.img is not None else p.cell_h) * scale
            row_h = max(row_h, img_h + (cap_h if cell.caption else 0))
        heights.append(row_h + 1)
    return heights


def _row_widths(p: Panel, scale: int) -> list[int]:
    """Rendered width of each grid row (cells only, an estimate of the captions: 6 px per character)."""
    def caption_w(cell) -> int:
        return 6 * len(cell.caption) + 4 if cell.caption else 0

    rows = [p.cells[start:start + p.cols] for start in range(0, len(p.cells), p.cols)]
    if not p.variable_cells:
        pitch = max([p.cell_w * scale] + [caption_w(cell) for cell in p.cells]) + 1
        return [p.cols * pitch for _ in rows]
    widths = []
    for row in rows:
        width = 0
        for cell in row:
            if cell.img is None and p.hide_empty:
                continue
            img_w = (cell.img.shape[1] if cell.img is not None else p.cell_w) * scale
            width += max(img_w, caption_w(cell)) + 1
        widths.append(width)
    return widths


def split_sheet_pages(sheet: Sheet, max_height: int = MAX_SHEET_HEIGHT,
                      max_pixels: int = MAX_SHEET_PIXELS) -> list[Sheet]:
    """Split a single-panel sheet into pages no taller than max_height and no larger than max_pixels, never
    breaking a row.

    Sheets that fit (or have several panels side by side) are returned unchanged as a single page."""
    if len(sheet.panels) != 1:
        return [sheet]
    p = sheet.panels[0]
    heights = _row_heights(p, sheet.scale)
    widths = _row_widths(p, sheet.scale)
    legend_h = 14 * len(sheet.legend) + (6 if sheet.legend else 0)
    head_h = 14 if (p.col_labels is not None or not p.variable_cells) else 0
    swatch_h = (16 + (10 if p.swatch_labels else 0)) if p.swatch else 0
    overhead = legend_h + (18 if p.title else 0) + swatch_h + head_h + 1
    left = 8 * max([len(label) for label in (p.row_labels or [])] + [0]) + 12      # row labels, generously
    legend_w = 7 * max([len(line) for line in sheet.legend] + [len(p.title)]) + 12

    def fits(width: int, height: int) -> bool:
        page_w = max(left + width + 1, legend_w)
        return height <= max_height - overhead and page_w * (height + overhead) <= max_pixels

    if fits(max(widths, default=0), sum(heights)):
        return [sheet]
    chunks, current, used, width = [], [], 0, 0
    for index, height in enumerate(heights):
        if current and not fits(max(width, widths[index]), used + height):
            chunks.append(current)
            current, used, width = [], 0, 0
        current.append(index)
        used += height
        width = max(width, widths[index])
    if current:
        chunks.append(current)
    labels = p.row_labels or [""] * len(heights)
    pages = []
    for number, rows in enumerate(chunks, start=1):
        cells = [cell for row in rows for cell in p.cells[row * p.cols:(row + 1) * p.cols]]
        panel = Panel(
            cells, p.cols, p.cell_w, p.cell_h,
            title=f"{p.title} (page {number}/{len(chunks)})" if p.title else f"page {number}/{len(chunks)}",
            col_labels=p.col_labels,
            row_labels=[labels[row] for row in rows],
            swatch=p.swatch,
            swatch_labels=p.swatch_labels,
            variable_cells=p.variable_cells,
            hide_empty=p.hide_empty,
        )
        pages.append(Sheet([panel], legend=list(sheet.legend), scale=sheet.scale, gap=sheet.gap))
    return pages


def tile_image(gfx: np.ndarray, pens: np.ndarray, transparent: int | None) -> np.ndarray:
    """Elemento (h, w) di indici pen -> (h, w) uint32 ARGB con alpha reale."""
    out = (pens[gfx].astype(np.uint32) | 0xFF000000).astype(np.uint32)
    if transparent is not None:
        out[gfx == transparent] = 0
    return out


def gray_pens(n: int) -> np.ndarray:
    lv = np.linspace(40, 230, max(n, 2)).astype(int)
    return np.array([0xFF000000 | (g << 16) | (g << 8) | g for g in lv], np.uint32)
