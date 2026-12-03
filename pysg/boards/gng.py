"""Ghosts'n Goblins (capcom/gng.cpp): sprite hardware. Fatti verificati: vedi CLAUDE.md."""
from __future__ import annotations

import numpy as np

from ..gfx import GfxLayout

SPRITE_REGION = ":sprites"
SPRITERAM_SHARE = ":spriteram"
SPRITE_LAYOUT = GfxLayout(
    width=16, height=16, total="frac:1/2", planes=4,
    planeoffset=("frac:1/2+4", "frac:1/2+0", 4, 0),
    xoffset=(0, 1, 2, 3, 8, 9, 10, 11, 256, 257, 258, 259, 264, 265, 266, 267),
    yoffset=tuple(i * 16 for i in range(16)),
    charincrement=64 * 8,
)
NCODES = 768            # 0x300: le ROM coprono solo 3/4 di ogni meta' della regione
PEN_BASE = 0x40
COLOR_GRAN = 16
NCOLORS = 4
TRANSPARENT = 15
Y_OFFSET = 16           # y schermo = y - 16
# Lo screenshot del frame N corrisponde alla sprite RAM letta dal frame notifier al frame N-2
# (buffer DMA buffered_spriteram8 + momento del notifier). Misurato su 36 screenshot: lat0 68.9%,
# lat1 71.0%, lat2 92.3%, lat3 71.8%.
SPRITERAM_LATENCY = 2

SPRITE_DTYPE = np.dtype([("offs", "<i4"), ("code", "<i4"), ("color", "<i4"),
                         ("flipx", "?"), ("flipy", "?"), ("x", "<i4"), ("y", "<i4")])


# ---------------------------------------------------------------- chars (fg) e tiles (bg)
CHAR_REGION, TILE_REGION = ":chars", ":tiles"
CHAR_LAYOUT = GfxLayout(
    width=8, height=8, total="frac:1/1", planes=2, planeoffset=(4, 0),
    xoffset=(0, 1, 2, 3, 8, 9, 10, 11), yoffset=tuple(i * 16 for i in range(8)), charincrement=16 * 8,
)
TILE_LAYOUT = GfxLayout(
    width=16, height=16, total="frac:1/3", planes=3, planeoffset=("frac:2/3", "frac:1/3", "frac:0/3"),
    xoffset=tuple(range(8)) + tuple(16 * 8 + i for i in range(8)), yoffset=tuple(i * 8 for i in range(16)),
    charincrement=32 * 8,
)
CHAR_PEN_BASE, CHAR_GRAN, CHAR_NCOLORS, CHAR_TRANSPARENT = 0x80, 4, 16, 3
TILE_PEN_BASE, TILE_GRAN, TILE_NCOLORS = 0x00, 8, 8
FG_SHARE, BG_SHARE = ":fgvideoram", ":bgvideoram"
SCROLL_WATCH = (0x3B08, 0x3B0B)          # scrollx lo/hi, scrolly lo/hi (registri write-only)
TILEMAP_ROWS = TILEMAP_COLS = 32


def parse_tilemap(ram: np.ndarray, color_mask: int) -> dict:
    """Video RAM gng (0x800): byte 0x000-0x3FF codice basso, 0x400-0x7FF attributo.
    attr: bit 7-6 codice alto, bit 5 flipy, bit 4 flipx, bit 3 priorita' (solo bg), colore = attr & mask.
    Ritorna array indicizzati per indice di tile nella RAM."""
    lo = ram[:0x400].astype(np.int32)
    attr = ram[0x400:0x800].astype(np.int32)
    return {"code": lo + ((attr & 0xC0) << 2), "color": attr & color_mask,
            "flipx": (attr & 0x10) != 0, "flipy": (attr & 0x20) != 0, "prio": (attr & 0x08) != 0}


def fg_tilemap(ram):   # TILEMAP_SCAN_ROWS: indice = riga*32 + colonna, tile 8x8
    return parse_tilemap(ram, 0x0F)


def bg_tilemap(ram):   # TILEMAP_SCAN_COLS: indice = colonna*32 + riga, tile 16x16
    return parse_tilemap(ram, 0x07)


def parse_spriteram(ram: np.ndarray) -> np.ndarray:
    """Entry nell'ordine di disegno (la prima finisce sotto). y gia' in coordinate schermo."""
    e = ram.reshape(-1, 4).astype(np.int32)[::-1]
    offs = np.arange(len(ram) - 4, -1, -4)
    attr = e[:, 1]
    out = np.empty(len(e), SPRITE_DTYPE)
    out["offs"] = offs
    out["code"] = e[:, 0] + ((attr << 2) & 0x300)
    out["color"] = (attr >> 4) & 3
    out["flipx"] = (attr & 0x04) != 0
    out["flipy"] = (attr & 0x08) != 0
    out["x"] = e[:, 3] - 0x100 * (attr & 1)
    out["y"] = e[:, 2] - Y_OFFSET
    return out


def visible(spr: np.ndarray, width: int, height: int) -> np.ndarray:
    return (spr["x"] > -16) & (spr["x"] < width) & (spr["y"] > -16) & (spr["y"] < height)
