"""Decoder generico guidato da gfx_layout (stessa semantica di MAME: bit offset 0 = MSB del byte)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class GfxLayout:
    width: int
    height: int
    total: str | int            # numero di elementi o "frac:num/den" (RGN_FRAC)
    planes: int
    planeoffset: tuple          # elementi int o "frac:num/den+bits"
    xoffset: tuple
    yoffset: tuple
    charincrement: int          # in bit


def _resolve(v, region_bits: int) -> int:
    """Risolve un offset con eventuale RGN_FRAC: int, oppure 'frac:1/2+4'."""
    if isinstance(v, int):
        return v
    expr = v.removeprefix("frac:")
    add = 0
    if "+" in expr:
        expr, a = expr.split("+")
        add = int(a, 0)
    num, den = (int(x) for x in expr.split("/"))
    return region_bits * num // den + add


def element_count(layout: GfxLayout, region_size: int) -> int:
    if isinstance(layout.total, int):
        return layout.total
    num, den = (int(x) for x in layout.total.removeprefix("frac:").split("/"))
    return (region_size * 8 * num // den) // layout.charincrement


def decode(region: np.ndarray, layout: GfxLayout) -> np.ndarray:
    """Decodifica tutti gli elementi: ritorna (count, height, width) uint8 di indici pen."""
    if region.ndim != 1 or region.size == 0:
        raise ValueError("Graphics region must be a non-empty one-dimensional array")

    bits_total = region.size * 8
    count = element_count(layout, region.size)
    planes = np.array([_resolve(p, bits_total) for p in layout.planeoffset], dtype=np.int64)
    xs = np.array(layout.xoffset, dtype=np.int64)
    ys = np.array(layout.yoffset, dtype=np.int64)
    weights = (1 << np.arange(layout.planes - 1, -1, -1)).astype(np.uint8)
    decoded = np.empty((count, layout.height, layout.width), dtype=np.uint8)
    chunk_size = 4096
    for start in range(0, count, chunk_size):
        end = min(start + chunk_size, count)
        base = np.arange(start, end, dtype=np.int64) * layout.charincrement
        # (chunk, planes, h, w)
        bitpos = base[:, None, None, None] + planes[None, :, None, None] + ys[None, None, :, None] + xs[None, None, None, :]
        byte = region[np.minimum(bitpos >> 3, region.size - 1)]
        bit = (byte >> (7 - (bitpos & 7))) & 1
        bit[bitpos >= bits_total] = 0
        decoded[start:end] = (bit.astype(np.uint8) * weights[None, :, None, None]).sum(axis=1)
    return decoded
