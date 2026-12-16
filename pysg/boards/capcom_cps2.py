"""MAME-derived CPS-2 graphics ROM, palette and object-RAM decoding."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..gfx import GfxLayout, decode

GFX_REGION = ":gfx"
OBJECT_RAM_SIZE = 0x2000
OBJECT_RAM_SHARES = (":objram1", ":objram2")
OBJECT_RAM_BANK_WATCH = (0x8040e0, 0x8040e1)
GFXRAM_SIZE = 0x30000
SCREEN_ORIGIN_X = 0x40
SCREEN_ORIGIN_Y = 0x10
LAYER_CONTROL_OFFSET = 0x26
SPRITE_PRIORITY_OFFSET = 0x04
TRANSPARENT = 15
COLOR_GRANULARITY = 16

SPRITE_LAYOUT = GfxLayout(
    width=16,
    height=16,
    total="frac:1/1",
    planes=4,
    planeoffset=(24, 16, 8, 0),
    xoffset=tuple(range(8)) + tuple(32 + i for i in range(8)),
    yoffset=tuple(i * 64 for i in range(16)),
    charincrement=4 * 16 * 16,
)

SCROLL1_LAYOUT = GfxLayout(
    width=8,
    height=8,
    total="frac:1/1",
    planes=4,
    planeoffset=(24, 16, 8, 0),
    xoffset=tuple(range(8)),
    yoffset=tuple(i * 64 for i in range(8)),
    charincrement=64 * 8,
)

SCROLL1_RIGHT_LAYOUT = GfxLayout(
    width=8,
    height=8,
    total="frac:1/1",
    planes=4,
    planeoffset=(24, 16, 8, 0),
    xoffset=tuple(32 + i for i in range(8)),
    yoffset=tuple(i * 64 for i in range(8)),
    charincrement=64 * 8,
)

SCROLL3_LAYOUT = GfxLayout(
    width=32,
    height=32,
    total="frac:1/1",
    planes=4,
    planeoffset=(24, 16, 8, 0),
    xoffset=tuple(range(8))
    + tuple(32 + i for i in range(8))
    + tuple(64 + i for i in range(8))
    + tuple(96 + i for i in range(8)),
    yoffset=tuple(i * 128 for i in range(32)),
    charincrement=4 * 32 * 32,
)


@dataclass(frozen=True)
class SpriteTile:
    code: int
    color_group: int
    flip_x: bool
    flip_y: bool
    priority: int


@dataclass(frozen=True)
class Cps2Sprite:
    x: int
    y: int
    width: int
    height: int
    color_group: int
    flip_x: bool
    flip_y: bool
    priority: int
    tile_codes: tuple[int, ...]
    # CPS-1 objects grouped by contact: (dx, dy, colour group offset) of every tile code, in pixels from the
    # object's top left; empty = the tiles fill a width x height grid with one colour group
    parts: tuple = ()


@dataclass(frozen=True)
class Cps2TileGraphics:
    scroll1: np.ndarray
    scroll1_right: np.ndarray
    scroll2: np.ndarray
    scroll3: np.ndarray


@dataclass(frozen=True)
class Cps2LayerImage:
    pixels: np.ndarray
    opaque: np.ndarray


def decode_tile_graphics(region: np.ndarray) -> Cps2TileGraphics:
    return Cps2TileGraphics(
        scroll1=decode(region, SCROLL1_LAYOUT),
        scroll1_right=decode(region, SCROLL1_RIGHT_LAYOUT),
        scroll2=decode(region, SPRITE_LAYOUT),
        scroll3=decode(region, SCROLL3_LAYOUT),
    )


TILEMAP_LAYERS = (1, 2, 3)
TILEMAP_TILE_SIZE = {1: 8, 2: 16, 3: 32}
TILEMAP_CODE_OFFSET = {1: 0x20000, 2: 0x10000, 3: 0x4000}
TILEMAP_COLOR_BASE = {1: 0x20, 2: 0x40, 3: 0x60}
# Tilemap RAM/CPS-A sampled at frame N matches the screenshot (and palette) of frame N+1 (19xx, 100% validated).
TILEMAP_LAG_FRAMES = 1
# Object RAM, output and CPS-B registers of frame N-2 match the screenshot of frame N (19xx, 100% validated).
SPRITE_LAG_FRAMES = 2


@dataclass(frozen=True)
class Cps2TilemapView:
    """Per visible pixel: tile code (index into the decoded set), attribute word, decoded set
    (scroll1 alternates the left/right 8-pixel half by tile column) and pixel inside the tile."""

    code: np.ndarray
    attr: np.ndarray
    gfx_set: np.ndarray
    pixel_x: np.ndarray
    pixel_y: np.ndarray


def enabled_tilemap_layers(layer_control: int, video_control: int) -> dict[int, bool]:
    return {
        1: bool(layer_control & 0x02),
        2: bool(layer_control & 0x04 and video_control & 0x04),
        3: bool(layer_control & 0x08 and video_control & 0x08),
    }


def tilemap_view(
    gfxram: np.ndarray,
    cps_a_regs: np.ndarray,
    layer: int,
    width: int,
    height: int,
) -> Cps2TilemapView:
    """Map every visible screen pixel of one CPS-2 64x64 scroll map to its tile (MAME 0.282 rules)."""
    if layer not in TILEMAP_LAYERS:
        raise ValueError(f"Expected CPS-2 scroll layer 1, 2 or 3, got {layer}")
    if gfxram.ndim != 1 or gfxram.size != GFXRAM_SIZE:
        raise ValueError(f"Expected 0x{GFXRAM_SIZE:x} bytes of CPS-2 GFX RAM, got 0x{gfxram.size:x}")
    if cps_a_regs.ndim != 1 or cps_a_regs.size != 0x40:
        raise ValueError(f"Expected 0x40 CPS-A register bytes, got 0x{cps_a_regs.size:x}")

    ram_words = np.asarray(gfxram, dtype=np.uint8).view(">u2")
    regs = np.asarray(cps_a_regs, dtype=np.uint8).view(">u2")
    map_word = ((int(regs[layer]) * 0x100) & 0x3ffff) & ~0x3fff
    map_words = ram_words[map_word // 2:map_word // 2 + 0x2000]
    if map_words.size != 0x2000:
        raise ValueError(f"CPS-2 scroll layer {layer} map exceeds GFX RAM")

    tile_size = (8, 16, 32)[layer - 1]
    map_pixels = tile_size * 64
    screen_x = np.arange(width, dtype=np.int64)[None, :] + SCREEN_ORIGIN_X
    screen_y = np.arange(height, dtype=np.int64)[:, None] + SCREEN_ORIGIN_Y
    scroll_x = int(regs[4 + 2 * layer])
    scroll_y = int(regs[5 + 2 * layer])
    source_y = (screen_y + scroll_y) % map_pixels

    if layer == 2 and int(regs[0x22 // 2]) & 1:
        other_word = ((int(regs[4]) * 0x100) & 0x3ffff) & ~0x7ff
        other_offsets = ram_words[other_word // 2:other_word // 2 + 0x400]
        if other_offsets.size != 0x400:
            raise ValueError("CPS-2 row-scroll table exceeds GFX RAM")
        row_offset = other_offsets[
            (np.arange(height, dtype=np.int64) + SCREEN_ORIGIN_Y + int(regs[0x20 // 2])) & 0x3ff
        ]
        source_x = (screen_x + scroll_x + row_offset[:, None]) % map_pixels
    else:
        source_x = (screen_x + scroll_x) % map_pixels

    tile_col = source_x // tile_size
    tile_row = source_y // tile_size
    if layer == 1:
        tile_index = (tile_row & 0x1f) + ((tile_col & 0x3f) << 5) + ((tile_row & 0x20) << 6)
    elif layer == 2:
        tile_index = (tile_row & 0x0f) + ((tile_col & 0x3f) << 4) + ((tile_row & 0x30) << 6)
    else:
        tile_index = (tile_row & 0x07) + ((tile_col & 0x3f) << 3) + ((tile_row & 0x38) << 6)

    code = map_words[2 * tile_index].astype(np.int64)
    attr = map_words[2 * tile_index + 1]
    if layer == 3:
        code &= 0x3fff
    code += TILEMAP_CODE_OFFSET[layer]
    if layer == 1:
        gfx_set = ((tile_index & 0x20) >> 5).astype(np.int64)
    else:
        gfx_set = np.zeros_like(code)

    pixel_x = source_x % tile_size
    pixel_y = source_y % tile_size
    pixel_x = np.where(attr & 0x20, tile_size - 1 - pixel_x, pixel_x)
    pixel_y = np.where(attr & 0x40, tile_size - 1 - pixel_y, pixel_y)
    return Cps2TilemapView(
        code=code,
        attr=np.broadcast_to(attr, (height, width)),
        gfx_set=np.broadcast_to(gfx_set, (height, width)),
        pixel_x=np.broadcast_to(pixel_x, (height, width)),
        pixel_y=np.broadcast_to(pixel_y, (height, width)),
    )


def tilemap_decoded_sets(graphics: Cps2TileGraphics, layer: int) -> tuple[np.ndarray, ...]:
    if layer == 1:
        return (graphics.scroll1, graphics.scroll1_right)
    if layer == 2:
        return (graphics.scroll2,)
    return (graphics.scroll3,)


def render_tilemap_layer(
    gfxram: np.ndarray,
    cps_a_regs: np.ndarray,
    palette: np.ndarray,
    graphics: Cps2TileGraphics,
    layer: int,
    width: int,
    height: int,
) -> Cps2LayerImage:
    """Render one CPS-2 64x64 scroll map into the captured visible screen area."""
    if palette.ndim != 1 or palette.size < 0x800:
        raise ValueError("Expected at least 0x800 CPS-2 palette entries")
    view = tilemap_view(gfxram, cps_a_regs, layer, width, height)
    code, attr = view.code, view.attr
    pens = np.full((height, width), TRANSPARENT, dtype=np.uint8)
    for gfx_set, decoded in enumerate(tilemap_decoded_sets(graphics, layer)):
        valid = (code < len(decoded)) & (view.gfx_set == gfx_set)
        if np.any(valid):
            pens[valid] = decoded[code[valid], view.pixel_y[valid], view.pixel_x[valid]]

    opaque = pens != TRANSPARENT
    color = TILEMAP_COLOR_BASE[layer] + (attr & 0x1f)
    palette_index = color.astype(np.int64) * COLOR_GRANULARITY + pens
    pixels = np.zeros((height, width), dtype=np.uint32)
    pixels[opaque] = palette[palette_index[opaque]] | 0xff000000
    return Cps2LayerImage(pixels=pixels, opaque=opaque)


def cps2_priority_masks(
    layer_control: int,
    sprite_priority: int,
) -> tuple[tuple[tuple[int, int], ...], tuple[int, ...]]:
    """Return MAME's CPS-2 tilemap order and sprite masks for each object priority."""
    layers = [(layer_control >> shift) & 3 for shift in (6, 8, 10, 12)]
    priorities = [(sprite_priority >> (4 * layer)) & 0x0f for layer in layers]
    if layers[0] == 0:
        layers[0], layers[1] = layers[1], 0
        priorities[0] = priorities[1]
    if layers[1] == 0:
        layers[1], layers[2] = layers[2], 0
        priorities[1] = priorities[2]
    if layers[2] == 0:
        layers[2] = layers[3]
        priorities[2] = priorities[3]

    mask0 = 0xaa
    mask1 = 0xcc
    if priorities[0] > priorities[1]:
        mask0 &= ~0x88
    if priorities[0] > priorities[2]:
        mask0 &= ~0xa0
    if priorities[1] > priorities[2]:
        mask1 &= ~0xc0

    masks = [0xff]
    for object_priority in range(1, 8):
        if all(object_priority <= priority for priority in priorities[:3]):
            masks.append(0xfe)
            continue
        mask = 0
        if object_priority <= priorities[0]:
            mask |= mask0
        if object_priority <= priorities[1]:
            mask |= mask1
        if object_priority <= priorities[2]:
            mask |= 0xf0
        masks.append(mask)

    order = tuple((layer, priorities[index]) for index, layer in enumerate(layers[:3]))
    return order, tuple(masks)


def decode_object_ram_bank(register_bytes: np.ndarray) -> int:
    if register_bytes.ndim != 1 or register_bytes.size != 2:
        raise ValueError("Expected two CPS-2 object RAM bank register bytes")
    return int(np.bitwise_or.reduce(register_bytes)) & 1


def iter_sprite_objects(
    object_ram: np.ndarray,
    output_registers: np.ndarray | None = None,
) -> list[Cps2Sprite]:
    """Decode MAME's big-endian CPS-2 share bytes into positioned sprite descriptors."""
    if object_ram.ndim != 1 or object_ram.size != OBJECT_RAM_SIZE:
        raise ValueError(
            f"Expected 0x{OBJECT_RAM_SIZE:x} bytes of CPS-2 object RAM, got 0x{object_ram.size:x}"
        )

    output_x = SCREEN_ORIGIN_X
    output_y = SCREEN_ORIGIN_Y
    if output_registers is not None:
        if output_registers.ndim != 1 or output_registers.size != 12:
            raise ValueError(
                f"Expected 12 bytes of CPS-2 output registers, got {output_registers.size}"
            )
        output_words = np.asarray(output_registers, dtype=np.uint8).view(">u2")
        output_x = int(output_words[4])
        output_y = int(output_words[5])
    x_offset = SCREEN_ORIGIN_X - output_x
    y_offset = SCREEN_ORIGIN_Y - output_y

    words = np.asarray(object_ram, dtype=np.uint8).view(">u2").tolist()      # Python ints once, not per value
    result = []
    for offset in range(0, len(words), 4):
        raw_x, raw_y, code, color = words[offset:offset + 4]
        if raw_y >= 0x8000 or color >= 0xff00:
            break
        if not (raw_x or raw_y or code or color):
            continue

        base_code = code + ((raw_y & 0x6000) << 3)
        flip_x = bool(color & 0x20)
        flip_y = bool(color & 0x40)
        color_group = color & 0x1f
        priority = (raw_x >> 13) & 0x07
        if color & 0xff00:
            width = ((color & 0x0f00) >> 8) + 1
            height = ((color & 0xf000) >> 12) + 1
        else:
            width = height = 1

        tile_codes = []
        for tile_y in range(height):
            for tile_x in range(width):
                if flip_y:
                    row = height - 1 - tile_y
                else:
                    row = tile_y
                if flip_x:
                    column = width - 1 - tile_x
                else:
                    column = tile_x

                if width == 1 and height == 1:
                    tile_code = base_code
                elif not flip_x and not flip_y:
                    tile_code = (
                        (base_code & ~0x0f)
                        + ((base_code + tile_x) & 0x0f)
                        + 0x10 * tile_y
                    )
                else:
                    tile_code = base_code + column + 0x10 * row
                tile_codes.append(tile_code)

        offset_x = output_x if color & 0x80 else 0
        offset_y = output_y if color & 0x80 else 0
        result.append(
            Cps2Sprite(
                x=(raw_x + offset_x + x_offset) & 0x3ff,
                y=(raw_y + offset_y + y_offset) & 0x3ff,
                width=width,
                height=height,
                color_group=color_group,
                flip_x=flip_x,
                flip_y=flip_y,
                priority=priority,
                tile_codes=tuple(tile_codes),
            )
        )
    return result


def sprite_tile_positions(sprite: Cps2Sprite) -> list[tuple[int, int, int]]:
    """Return (code, x, y) per tile in visible-screen coordinates.

    MAME 0.282 (cps2_render_sprites) wraps every tile position to 10 bits on its own, so the
    lower rows of a block that starts above the top edge (or left of the left edge) come back
    on screen.
    """
    positions = []
    for tile_index, code in enumerate(sprite.tile_codes):
        tile_y, tile_x = divmod(tile_index, sprite.width)
        x = (sprite.x + tile_x * 16) & 0x3ff
        y = (sprite.y + tile_y * 16) & 0x3ff
        positions.append((code, x - SCREEN_ORIGIN_X, y - SCREEN_ORIGIN_Y))
    return positions


def iter_sprite_tiles(object_ram: np.ndarray) -> list[SpriteTile]:
    """Expand CPS-2 object entries into the 16x16 tiles they reference."""
    return [
        SpriteTile(code, sprite.color_group, sprite.flip_x, sprite.flip_y, sprite.priority)
        for sprite in iter_sprite_objects(object_ram)
        for code in sprite.tile_codes
    ]
