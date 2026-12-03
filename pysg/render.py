"""Compositing sprite -> buffer ARGB e scrittura PNG RGBA."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image


def argb_to_image(buf: np.ndarray) -> Image.Image:
    """buf (H, W) uint32 0xAARRGGBB -> PIL RGBA."""
    rgba = np.stack([(buf >> 16) & 0xFF, (buf >> 8) & 0xFF, buf & 0xFF, (buf >> 24) & 0xFF], axis=-1)
    return Image.fromarray(rgba.astype(np.uint8), "RGBA")


def save_png(buf: np.ndarray, path: str | Path) -> None:
    argb_to_image(buf).save(path, optimize=True)


def blit(dst: np.ndarray, tile: np.ndarray, x: int, y: int, pens: np.ndarray, transparent: int,
         flipx: bool = False, flipy: bool = False) -> None:
    """Disegna tile (h, w) di indici pen su dst (H, W) uint32 ARGB, con clipping."""
    if flipx:
        tile = tile[:, ::-1]
    if flipy:
        tile = tile[::-1, :]
    h, w = tile.shape
    H, W = dst.shape
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, W), min(y + h, H)
    if x0 >= x1 or y0 >= y1:
        return
    sub = tile[y0 - y:y1 - y, x0 - x:x1 - x]
    mask = sub != transparent
    region = dst[y0:y1, x0:x1]
    region[mask] = pens[sub[mask]] | 0xFF000000
