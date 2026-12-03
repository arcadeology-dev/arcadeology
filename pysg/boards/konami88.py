"""'88 Games (Konami): graphics layouts and runtime colour decoding."""
from __future__ import annotations

import numpy as np

from ..gfx import GfxLayout

TILE_REGION = ":k052109"
SPRITE_REGION = ":k051960"
ZOOM_REGION = ":k051316"
PALETTE_SHARE = ":palette"

TILE_RAM_READ = "tile_ram"
ZOOM_RAM_READ = "zoom_ram"
SPRITE_RAM_READ = "sprite_ram"

TILE_LAYOUT = GfxLayout(
    width=8, height=8, total="frac:1/1", planes=4,
    planeoffset=(24, 16, 8, 0), xoffset=tuple(range(8)),
    yoffset=tuple(i * 32 for i in range(8)), charincrement=32 * 8,
)

SPRITE_LAYOUT = GfxLayout(
    width=16, height=16, total="frac:1/1", planes=4,
    planeoffset=(0, 8, 16, 24),
    xoffset=tuple(range(8)) + tuple(256 + i for i in range(8)),
    yoffset=tuple(i * 32 for i in range(8)) + tuple((16 + i) * 32 for i in range(8)),
    charincrement=128 * 8,
)

ZOOM_LAYOUT = GfxLayout(
    width=16, height=16, total="frac:1/1", planes=4,
    planeoffset=(0, 1, 2, 3), xoffset=tuple(i * 4 for i in range(16)),
    yoffset=tuple(i * 64 for i in range(16)), charincrement=128 * 8,
)

TILE_COLOR_BASES = (1024 // 16, 0, 256 // 16)
SPRITE_COLOR_BASE = 512 // 16
ZOOM_COLOR_BASE = 768 // 16
TRANSPARENT = 0
COLOR_GRANULARITY = 16

SPRITE_SIZE_WIDTH = (1, 2, 1, 2, 4, 2, 4, 8)
SPRITE_SIZE_HEIGHT = (1, 1, 2, 2, 2, 4, 4, 8)
SPRITE_X_OFFSETS = (0, 1, 4, 5, 16, 17, 20, 21)
SPRITE_Y_OFFSETS = (0, 2, 8, 10, 32, 34, 40, 42)


def decode_tile_ram(ram: np.ndarray, layer: int) -> tuple[np.ndarray, np.ndarray]:
    """Return decoded code and palette-group arrays for one K052109 layer."""
    if ram.size != 0x3800:
        raise ValueError(f"Expected 0x3800 bytes of K052109 RAM, got 0x{ram.size:x}")
    if layer not in (0, 1, 2):
        raise ValueError(f"Invalid K052109 layer: {layer}")

    color = ram[layer * 0x800:(layer + 1) * 0x800].astype(np.int32)
    code = ram[0x2000 + layer * 0x800:0x2800 + layer * 0x800].astype(np.int32)
    addrmap = int(ram[0x1c00])
    banks = (int(ram[0x1d80]) & 0x0f, int(ram[0x1d80]) >> 4,
             int(ram[0x1f00]) & 0x0f, int(ram[0x1f00]) >> 4)
    bank = np.asarray(banks, dtype=np.int32)[(color & 0x0c) >> 2]
    if not (addrmap & 0x40):
        color = (color & 0xf3) | ((bank & 0x03) << 2)
    bank >>= 2
    code |= (color & 0x0f) << 8
    code |= bank << 12
    colorbase = TILE_COLOR_BASES[layer]
    palette_group = colorbase + ((color & 0xf0) >> 4)
    return code, palette_group


def sprite_codes_and_color(ram: np.ndarray) -> list[tuple[int, int]]:
    """Return constituent 16x16 codes and palette groups for active K051960 entries."""
    if ram.size != 0x400:
        raise ValueError(f"Expected 0x400 bytes of K051960 RAM, got 0x{ram.size:x}")
    sprites = ram.reshape(-1, 8)
    result = []
    for entry in sprites:
        if not (int(entry[0]) & 0x80):
            continue
        code = int(entry[2]) + ((int(entry[1]) & 0x1f) << 8)
        size = (int(entry[1]) >> 5) & 7
        width, height = SPRITE_SIZE_WIDTH[size], SPRITE_SIZE_HEIGHT[size]
        if width >= 2:
            code &= ~0x01
        if height >= 2:
            code &= ~0x02
        if width >= 4:
            code &= ~0x04
        if height >= 4:
            code &= ~0x08
        if width >= 8:
            code &= ~0x10
        if height >= 8:
            code &= ~0x20
        color = SPRITE_COLOR_BASE + (int(entry[3]) & 0x0f)
        for y in range(height):
            for x in range(width):
                result.append((code + SPRITE_X_OFFSETS[x] + SPRITE_Y_OFFSETS[y], color))
    return result


def decode_zoom_ram(ram: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return tile codes and palette groups from the K051316 map RAM."""
    if ram.size != 0x800:
        raise ValueError(f"Expected 0x800 bytes of K051316 RAM, got 0x{ram.size:x}")
    code = ram[:0x400].astype(np.int32)
    attr = ram[0x400:].astype(np.int32)
    code |= (attr & 0x07) << 8
    color = ZOOM_COLOR_BASE + ((attr & 0x38) >> 3) + ((attr & 0x80) >> 4)
    return code, color
