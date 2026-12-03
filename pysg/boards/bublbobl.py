"""Bubble Bobble (taito/bublbobl.cpp): tutta la grafica (sprite, muri, testi) e' composta da "oggetti".

Modello (dal driver MAME, screen_update di bublbobl_v.cpp):
  - object RAM (0x300): voci da 4 byte [y, gfx_num, x, attr]; voce tutta a zero = vuota.
  - gfx_num seleziona un blocco da 0x80 byte nella video RAM:  offs = (gfx_num & 0x1F) * 0x80, | 0x1000 se (gfx_num & 0xA0) == 0xA0,
    e una riga della PROM di forma: prom[0x80 + ((gfx_num & 0xE0) >> 1)].
  - Ogni oggetto e' largo 2 caratteri (16 px) e alto fino a 32 caratteri; per ogni riga yc (0..31) la PROM dice:
      bit 3 -> riga saltata; bit 2 = 0 -> nuova colonna (sx = x dell'oggetto); bit 1-0 -> sotto-blocco da 0x10 byte.
  - Cella: goffs = offs + xc*0x40 + (yc & 7)*2 + (prom & 3)*0x10;  code = vram[goffs] + 256*(vram[goffs+1] & 3) + 1024*(attr & 0x0F)
    color = (vram[goffs+1] >> 2) & 0x0F, flipx = vram[goffs+1] & 0x40, flipy = & 0x80; x = sx + xc*8, y = (-y_obj + yc*8) & 0xFF.
  - Dopo ogni oggetto sx += 16 (gli oggetti consecutivi senza "nuova colonna" si affiancano).
  - Caratteri 8x8 a 4 bpp, pen 15 trasparente, palette = color*16 + pen. Fondo dello schermo = pen 255.
"""
from __future__ import annotations

import numpy as np

from ..gfx import GfxLayout

GFX_REGION, PROM_REGION = ":gfx1", ":proms"
OBJECTRAM, VIDEORAM = ":objectram", ":videoram"
CHAR_LAYOUT = GfxLayout(
    width=8, height=8, total="frac:1/2", planes=4,
    planeoffset=(0, 4, "frac:1/2+0", "frac:1/2+4"),
    xoffset=(3, 2, 1, 0, 8 + 3, 8 + 2, 8 + 1, 8 + 0),
    yoffset=tuple(i * 16 for i in range(8)),
    charincrement=16 * 8,
)
TRANSPARENT = 15
GRAN, NCOLORS = 16, 16
BACKGROUND_PEN = 255


def cells(objectram: np.ndarray, videoram: np.ndarray, prom: np.ndarray):
    """Elenca le celle 8x8 disegnate, nell'ordine di disegno: (code, color, flipx, flipy, x, y, obj_index).
    Coordinate in pixel sul bitmap 256x256 (y gia' modulo 256)."""
    out = []
    sx = 0
    om = objectram.astype(np.int32)
    vr = videoram.astype(np.int32)
    for offs in range(0, len(om), 4):
        if not (om[offs] | om[offs + 1] | om[offs + 2] | om[offs + 3]):
            continue
        gfx_num, gfx_attr = om[offs + 1], om[offs + 3]
        prom_line = prom[0x80 + ((gfx_num & 0xE0) >> 1):]
        gfx_offs = (gfx_num & 0x1F) * 0x80
        if (gfx_num & 0xA0) == 0xA0:
            gfx_offs |= 0x1000
        sy = -om[offs]
        for yc in range(32):
            pl = int(prom_line[yc // 2])
            if pl & 0x08:
                continue
            if not (pl & 0x04):
                sx = om[offs + 2]
                if gfx_attr & 0x40:
                    sx -= 256
            for xc in range(2):
                g = gfx_offs + xc * 0x40 + (yc & 7) * 0x02 + (pl & 0x03) * 0x10
                a = vr[g + 1]
                code = vr[g] + 256 * (a & 0x03) + 1024 * (gfx_attr & 0x0F)
                out.append((code, (a & 0x3C) >> 2, bool(a & 0x40), bool(a & 0x80),
                            sx + xc * 8, (sy + yc * 8) & 0xFF, offs // 4))
        sx += 16
    return out


def code_colors(objectram: np.ndarray, videoram: np.ndarray, prom: np.ndarray, cache: dict) -> set:
    """Set of (code, color) drawn in a frame: same result as {(c[0], c[1]) for c in cells(...)}, but much faster.
    Code and colour of a cell do not depend on the object's position, only on gfx_num, the bank bits of attr and the
    object's 0x80-byte block of video RAM, so the per-object result is cached in `cache` (reuse it across frames)."""
    out = set()
    raw = objectram.tobytes()
    for offs in range(0, len(raw), 4):
        y, gfx_num, x, gfx_attr = raw[offs:offs + 4]
        if not (y | gfx_num | x | gfx_attr):
            continue
        gfx_offs = (gfx_num & 0x1F) * 0x80
        if (gfx_num & 0xA0) == 0xA0:
            gfx_offs |= 0x1000
        block = videoram[gfx_offs:gfx_offs + 0x80].tobytes()
        key = (gfx_num, gfx_attr & 0x0F, block)
        found = cache.get(key)
        if found is None:
            found = set()
            prom_line = prom[0x80 + ((gfx_num & 0xE0) >> 1):]
            for yc in range(32):
                pl = int(prom_line[yc // 2])
                if pl & 0x08:
                    continue
                for xc in range(2):
                    g = xc * 0x40 + (yc & 7) * 0x02 + (pl & 0x03) * 0x10
                    a = block[g + 1]
                    found.add((block[g] + 256 * (a & 0x03) + 1024 * (gfx_attr & 0x0F), (a & 0x3C) >> 2))
            found = frozenset(found)
            cache[key] = found
        out |= found
    return out


QUAD = 4           # gli oggetti 16x16 usano 4 codici consecutivi: c, c+1 (sopra), c+2, c+3 (sotto)
LATENCY = 1         # misurato: lo schermo del frame N corrisponde a object/video RAM del frame N-1 (100% dei pixel)
Y_OFFSET = 16       # area visibile = righe 16..239 del bitmap 256x256


def quad_image(chars, codes_colors, transparent=TRANSPARENT):
    """Compone un 16x16 da 4 caratteri. codes_colors: lista di 4 (code, pens16) o None (cella vuota/ignota gia' risolta)."""
    out = np.zeros((16, 16), np.uint32)
    for k, cc in enumerate(codes_colors):
        if cc is None:
            continue
        code, pens = cc
        t = chars[code]
        im = (pens[t].astype(np.uint32) | 0xFF000000).astype(np.uint32)
        im[t == transparent] = 0
        y, x = (k // 2) * 8, (k % 2) * 8
        out[y:y + 8, x:x + 8] = im
    return out


def render(objectram, videoram, prom, chars, pens) -> np.ndarray:
    """Bitmap 256x256 uint32 ARGB come lo disegna MAME (prima del ritaglio dell'area visibile)."""
    buf = np.full((256, 256), int(pens[BACKGROUND_PEN]) | 0xFF000000, np.uint32)
    for code, color, fx, fy, x, y, _ in cells(objectram, videoram, prom):
        t = chars[code]
        if fx:
            t = t[:, ::-1]
        if fy:
            t = t[::-1, :]
        for dy in range(8):
            yy = y + dy
            if not (0 <= yy < 256):
                continue
            row = t[dy]
            for dx in range(8):
                xx = x + dx
                if 0 <= xx < 256 and row[dx] != TRANSPARENT:
                    buf[yy, xx] = int(pens[color * GRAN + row[dx]]) | 0xFF000000
    return buf
