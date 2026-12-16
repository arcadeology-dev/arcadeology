"""SNK Neo Geo (MVS) video decoding, derived from MAME 0.282 neogeo_spr.cpp / neogeo.cpp behaviour.

Validated pixel-perfect against MAME snapshots of Metal Slug (see CLAUDE.md, "Neo Geo"). The sprite VRAM and the
palette RAM are not memory shares: the capture plugin reads them as save state items (`0/m_videoram` of
`:spritegen`, `0/m_paletteram` of the root device) at the end of each frame, and they describe that same frame
(no buffering delay, unlike the CPS-2 object RAM).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..i18n import tr

# MAME regions (cartridge slot 1) and save state items
SPRITE_REGION = ":cslot1:sprites"
FIXED_REGION = ":cslot1:fixed"
FIXED_BIOS_REGION = ":fixedbios"
ZOOMY_REGION = ":spritegen:zoomy"
ITEM_VIDEORAM = "videoram"
ITEM_PALETTERAM = "paletteram"
ITEM_PALETTE_BANK = "palette_bank"
ITEM_SCREEN_SHADOW = "screen_shadow"
ITEM_AUTO_ANIMATION_COUNTER = "auto_animation_counter"
ITEM_AUTO_ANIMATION_DISABLED = "auto_animation_disabled"
ITEM_FIXED_LAYER_SOURCE = "fixed_layer_source"

# The plugin's screenshot of frame N (machine frame notifier) shows the picture drawn from the VRAM read at the end
# of frame N-1 (measured on mslug: 100% at lag 1). The VRAM itself describes its own frame (frame_done probes: lag 0).
SCREENSHOT_LAG_FRAMES = 1

VRAM_WORDS = 0x8800
SCB1, FIX_MAP, SCB2, SCB3, SCB4 = 0x0000, 0x7000, 0x8000, 0x8200, 0x8400
MAX_SPRITES = 381
MAX_SPRITES_PER_LINE = 96
PALETTE_BANK_WORDS = 0x1000
BACKGROUND_PEN = 0x0FFF
SCREEN_WIDTH = 320
FIRST_LINE, LAST_LINE = 16, 239          # visible scanlines (MAME NEOGEO_VBEND .. NEOGEO_VBSTART - 1)
SCREEN_HEIGHT = LAST_LINE - FIRST_LINE + 1
X_WRAP = 0x200
TILE_BYTES = 128
FIX_TILE_BYTES = 32

# MAME zoom_x_tables: which of the 16 tile columns are drawn for each horizontal shrink value
ZOOM_X_TABLES = np.array([
    [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], [0, 0, 1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
    [0, 0, 1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 0], [0, 0, 1, 0, 1, 0, 1, 0, 1, 0, 0, 0, 1, 0, 1, 0],
    [0, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0], [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
    [1, 0, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0], [1, 0, 1, 1, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0],
    [1, 0, 1, 1, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 1], [1, 0, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 0, 1, 1],
    [1, 0, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1], [1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1],
    [1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
], dtype=bool)


# ---------------------------------------------------------------------------------------------------- graphics
def decode_sprite_tiles(region: np.ndarray) -> np.ndarray:
    """C ROM region (as MAME loads it, c1/c2 byte-interleaved) -> (tiles, 16, 16) pens 0-15.

    A tile is 128 bytes: the right 8 columns at 0x00-0x3F, the left 8 at 0x40-0x7F; each row is 4 bytes
    (bitplanes 0, 2, 1, 3) and pixel x is bit x (LSB = leftmost)."""
    data = np.asarray(region, dtype=np.uint8)
    count = len(data) // TILE_BYTES
    rows = data[: count * TILE_BYTES].reshape(count, 2, 16, 4)
    bits = np.arange(8, dtype=np.uint8)
    planes = [(rows[:, :, :, byte, None] >> bits) & 1 for byte in range(4)]
    pens = planes[0] | (planes[2] << 1) | (planes[1] << 2) | (planes[3] << 3)
    return np.concatenate([pens[:, 1], pens[:, 0]], axis=2).astype(np.uint8)


def decode_fix_tiles(region: np.ndarray) -> np.ndarray:
    """S ROM / sfix region -> (tiles, 8, 8) pens: byte columns at 0x10, 0x18, 0x00, 0x08, low nibble = left pixel."""
    data = np.asarray(region, dtype=np.uint8)
    raw = data[: len(data) // FIX_TILE_BYTES * FIX_TILE_BYTES].reshape(-1, FIX_TILE_BYTES)
    tiles = np.zeros((raw.shape[0], 8, 8), np.uint8)
    for column, offset in enumerate((0x10, 0x18, 0x00, 0x08)):
        block = raw[:, offset:offset + 8]
        tiles[:, :, 2 * column] = block & 0x0F
        tiles[:, :, 2 * column + 1] = block >> 4
    return tiles


# ----------------------------------------------------------------------------------------------------- palette
def _resistor_weights(pulldown: float = 0.0, scaler: float | None = None) -> tuple[list[float], float]:
    """MAME compute_resistor_weights for the 5 colour resistors (3900, 2200, 1000, 470, 220 ohm)."""
    resistances = (3900, 2200, 1000, 470, 220)
    weights = []
    for n in range(len(resistances)):
        r0 = 1.0 / pulldown if pulldown else 1e-12
        r1 = 1e-12
        for j, resistance in enumerate(resistances):
            if j == n:
                r1 += 1.0 / resistance
            else:
                r0 += 1.0 / resistance
        r0, r1 = 1.0 / r0, 1.0 / r1
        weights.append(255 * r0 / (r1 + r0))
    if scaler is None:
        scaler = 255 / sum(weights)
    return [weight * scaler for weight in weights], scaler


def _channel_table(weights: list[float]) -> np.ndarray:
    return np.array(
        [int(sum(weights[bit] for bit in range(5) if value >> bit & 1) + 0.5) for value in range(32)], np.uint8
    )


_NORMAL, _SCALER = _resistor_weights()
# [shadow][dark] -> 32-entry channel table. Normal is confirmed on 31 values of Metal Slug; dark and shadow follow
# the same MAME formula (pull-downs 8200 and 150 ohm) and are not yet confirmed on a captured scene.
CHANNEL_TABLES = np.stack([
    np.stack([_channel_table(_NORMAL), _channel_table(_resistor_weights(8200, _SCALER)[0])]),
    np.stack([
        _channel_table(_resistor_weights(150, _SCALER)[0]),
        _channel_table(_resistor_weights(1.0 / (1.0 / 8200 + 1.0 / 150), _SCALER)[0]),
    ]),
])


def palette_rgb(words: np.ndarray, shadow: bool = False) -> np.ndarray:
    """Palette RAM words -> (..., 3) uint8 RGB (5 bits per channel: 4 high bits + shared LSB, bit 15 = dark)."""
    words = np.asarray(words, dtype=np.uint16).astype(np.int32)
    dark = (words >> 15) & 1
    red = ((words >> 7) & 0x1E) | ((words >> 14) & 1)
    green = ((words >> 3) & 0x1E) | ((words >> 13) & 1)
    blue = ((words << 1) & 0x1E) | ((words >> 12) & 1)
    table = CHANNEL_TABLES[int(bool(shadow))]
    return np.stack([table[dark, red], table[dark, green], table[dark, blue]], axis=-1)


# ---------------------------------------------------------------------------------------------- sprite list
@dataclass(frozen=True)
class SpriteEntry:
    number: int
    x: int
    y: int              # top line in the 512-line sprite space (0x200 - SCB3 y)
    rows: int           # SCB3 height in tiles (0 = not drawn, > 0x20 = full mode, repeats the strip)
    zoom_x: int         # horizontal shrink 0-15 (width = zoom_x + 1 pixels)
    zoom_y: int         # vertical shrink 0-255 (0xFF = full size)
    chain: int          # number of the first sprite of its sticky chain (itself if not sticky)


def sprite_entries(vram: np.ndarray) -> list[SpriteEntry]:
    """Sprites 0-380 in drawing order with sticky chains resolved (MAME get_sprite_list / draw_sprites)."""
    vram = np.asarray(vram, dtype=np.uint16)
    entries = []
    x = y = rows = zoom_x = zoom_y = 0
    chain = 0
    for number in range(MAX_SPRITES):
        y_control = int(vram[SCB3 + number])
        zoom_control = int(vram[SCB2 + number])
        if y_control & 0x40:
            x = (x + zoom_x + 1) & 0x1FF
            zoom_x = (zoom_control >> 8) & 0x0F
        else:
            y = 0x200 - (y_control >> 7)
            x = int(vram[SCB4 + number]) >> 7
            zoom_y = zoom_control & 0xFF
            zoom_x = (zoom_control >> 8) & 0x0F
            rows = y_control & 0x3F
            chain = number
        entries.append(SpriteEntry(number, x, y, rows, zoom_x, zoom_y, chain))
    return entries


def sprite_covers_line(entry: SpriteEntry, scanline: int) -> bool:
    if entry.rows == 0:
        return False
    rows = min(entry.rows, 0x20)
    max_y = (entry.y + rows * 16 - 1) & 0x1FF
    if max_y >= entry.y:
        return entry.y <= scanline <= max_y
    return scanline >= entry.y or scanline <= max_y


def sprite_line_source(entry: SpriteEntry, scanline: int, zoomy: np.ndarray) -> tuple[int, int]:
    """(tile slot 0-31 in the sprite's SCB1 column, row 0-15 inside that tile) shown on the scanline."""
    sprite_line = (scanline - entry.y) & 0x1FF
    zoom_line = sprite_line & 0xFF
    invert = bool(sprite_line & 0x100)
    if invert:
        zoom_line ^= 0xFF
    if entry.rows > 0x20:
        period = (entry.zoom_y + 1) << 1
        zoom_line %= period
        if zoom_line > entry.zoom_y:
            zoom_line = period - 1 - zoom_line
            invert = not invert
    value = int(zoomy[(entry.zoom_y << 8) | zoom_line])
    row, slot = value & 0x0F, value >> 4
    if invert:
        row ^= 0x0F
        slot ^= 0x1F
    return slot, row


@dataclass(frozen=True)
class TileRef:
    code: int
    palette: int
    flip_x: bool
    flip_y: bool


def sprite_tile(vram: np.ndarray, number: int, slot: int, animation_counter: int, animation_disabled: bool) -> TileRef:
    """SCB1 tile of a sprite slot with the auto-animation bits substituted (as MAME draws it)."""
    offset = SCB1 + (number << 6) + (slot << 1)
    attr = int(vram[offset + 1])
    code = ((attr << 12) & 0xF0000) | int(vram[offset])
    if not animation_disabled:
        if attr & 0x0008:
            code = (code & ~0x07) | (animation_counter & 0x07)
        elif attr & 0x0004:
            code = (code & ~0x03) | (animation_counter & 0x03)
    return TileRef(code, attr >> 8, bool(attr & 1), bool(attr & 2))


# ------------------------------------------------------------------------------------------------- frame state
@dataclass
class NeoGeoFrame:
    vram: np.ndarray            # uint16[VRAM_WORDS]
    palette_ram: np.ndarray     # uint16[2 * PALETTE_BANK_WORDS]
    palette_bank: int = 0       # MAME m_palette_bank: word offset of the active bank (0 or 0x1000)
    screen_shadow: bool = False
    animation_counter: int = 0
    animation_disabled: bool = False
    fixed_layer_source: int = 1     # 1 = cartridge S ROM, 0 = BIOS sfix

    def active_palette(self) -> np.ndarray:
        base = PALETTE_BANK_WORDS if self.palette_bank else 0
        return np.asarray(self.palette_ram, dtype=np.uint16)[base:base + PALETTE_BANK_WORDS]


@dataclass
class NeoGeoGraphics:
    sprites: np.ndarray         # (tiles, 16, 16)
    fixed: np.ndarray           # (tiles, 8, 8) cartridge S ROM
    fixed_bios: np.ndarray      # (tiles, 8, 8) BIOS sfix
    zoomy: np.ndarray           # uint8[0x10000]

    @classmethod
    def from_regions(cls, region) -> "NeoGeoGraphics":
        """`region(tag)` returns the raw bytes of a MAME region (e.g. Session.region)."""
        return cls(
            decode_sprite_tiles(region(SPRITE_REGION)),
            decode_fix_tiles(region(FIXED_REGION)),
            decode_fix_tiles(region(FIXED_BIOS_REGION)),
            np.asarray(region(ZOOMY_REGION), dtype=np.uint8),
        )


def render_sprite_pens(frame: NeoGeoFrame, graphics: NeoGeoGraphics, pens: np.ndarray) -> None:
    """Draw the sprites into `pens` ((224, 320) palette indices of the active bank), MAME order and clipping."""
    entries = [entry for entry in sprite_entries(frame.vram) if entry.rows]
    tiles = graphics.sprites
    for scanline in range(FIRST_LINE, LAST_LINE + 1):
        line = pens[scanline - FIRST_LINE]
        drawn = 0
        for entry in entries:
            if not sprite_covers_line(entry, scanline):
                continue
            drawn += 1
            if drawn > MAX_SPRITES_PER_LINE:
                break
            slot, row = sprite_line_source(entry, scanline, graphics.zoomy)
            tile = sprite_tile(frame.vram, entry.number, slot, frame.animation_counter, frame.animation_disabled)
            if tile.flip_y:
                row ^= 0x0F
            source = tiles[tile.code % len(tiles), row]
            if tile.flip_x:
                source = source[::-1]
            source = source[ZOOM_X_TABLES[entry.zoom_x]]
            xs = (entry.x + np.arange(len(source))) & 0x1FF
            keep = (source != 0) & (xs < SCREEN_WIDTH)
            line[xs[keep]] = (tile.palette << 4) + source[keep].astype(np.int32)


def render_fix_pens(frame: NeoGeoFrame, graphics: NeoGeoGraphics, pens: np.ndarray) -> None:
    tiles = graphics.fixed if frame.fixed_layer_source else graphics.fixed_bios
    words = np.asarray(frame.vram[FIX_MAP:FIX_MAP + 40 * 32], dtype=np.int32).reshape(40, 32).T   # [row][col]
    pixels = tiles[(words & 0x0FFF) % len(tiles)]                        # (32, 40, 8, 8)
    layer = pixels.transpose(0, 2, 1, 3).reshape(256, 320).astype(np.int32)
    colors = np.repeat(np.repeat(words >> 12, 8, axis=0), 8, axis=1)
    layer = layer[FIRST_LINE:LAST_LINE + 1]
    colors = colors[FIRST_LINE:LAST_LINE + 1]
    opaque = layer != 0
    pens[opaque] = (colors[opaque] << 4) + layer[opaque]


def render_pens(frame: NeoGeoFrame, graphics: NeoGeoGraphics) -> np.ndarray:
    """(224, 320) indices into the active palette bank: background, sprites, then the fix layer on top."""
    pens = np.full((SCREEN_HEIGHT, SCREEN_WIDTH), BACKGROUND_PEN, np.int32)
    render_sprite_pens(frame, graphics, pens)
    render_fix_pens(frame, graphics, pens)
    return pens


def render_rgb(frame: NeoGeoFrame, graphics: NeoGeoGraphics) -> np.ndarray:
    return palette_rgb(frame.active_palette(), frame.screen_shadow)[render_pens(frame, graphics)]


# ------------------------------------------------------------------------------------------------- sessions
SESSION_ITEMS = (
    ITEM_VIDEORAM, ITEM_PALETTERAM, ITEM_PALETTE_BANK, ITEM_SCREEN_SHADOW,
    ITEM_AUTO_ANIMATION_COUNTER, ITEM_AUTO_ANIMATION_DISABLED, ITEM_FIXED_LAYER_SOURCE,
)


class NeoGeoSessionFrames:
    """Frame states of a spritegrab session of a Neo Geo game (`frame_items` captured by the plugin)."""

    def __init__(self, session):
        missing = [tag for tag in SESSION_ITEMS if not session.has_item(tag)]
        if missing:
            raise ValueError(tr("The session {session} lacks the Neo Geo data: {items}").format(
                session=session.path.name, items=', '.join(missing)))
        self.session = session
        self.vram = session.item_frames(ITEM_VIDEORAM)
        self.palette = session.item_frames(ITEM_PALETTERAM)
        self.values = {
            tag: session.item_values(tag)
            for tag in SESSION_ITEMS if tag not in (ITEM_VIDEORAM, ITEM_PALETTERAM)
        }

    def has(self, index: int) -> bool:
        """True if frame index (0 = frame 1) has its VRAM saved (sparse captures keep 1 frame every N)."""
        from ..session import share_has_frame

        return share_has_frame(self.vram, index) and share_has_frame(self.palette, index)

    def active_palette(self, index: int) -> np.ndarray:
        base = PALETTE_BANK_WORDS if int(self.values[ITEM_PALETTE_BANK][index]) else 0
        return np.asarray(self.palette[index]).view("<u2")[base:base + PALETTE_BANK_WORDS]

    def frame(self, index: int) -> NeoGeoFrame:
        value = lambda tag: int(self.values[tag][index])
        return NeoGeoFrame(
            vram=np.asarray(self.vram[index]).view("<u2"),
            palette_ram=np.asarray(self.palette[index]).view("<u2"),
            palette_bank=value(ITEM_PALETTE_BANK),
            screen_shadow=bool(value(ITEM_SCREEN_SHADOW)),
            animation_counter=value(ITEM_AUTO_ANIMATION_COUNTER),
            animation_disabled=bool(value(ITEM_AUTO_ANIMATION_DISABLED)),
            fixed_layer_source=value(ITEM_FIXED_LAYER_SOURCE),
        )


def screenshot_rgb(argb: np.ndarray) -> np.ndarray:
    argb = np.asarray(argb, dtype=np.uint32)
    return np.stack([(argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF], axis=-1).astype(np.uint8)


def validate_session(session, graphics: NeoGeoGraphics | None = None, limit: int | None = None,
                     mismatch_dir=None, lag: int = SCREENSHOT_LAG_FRAMES) -> dict:
    """Render the frame before every screenshot (SCREENSHOT_LAG_FRAMES) when its VRAM was saved and compare it
    pixel by pixel with MAME's screen."""
    frames = NeoGeoSessionFrames(session)
    graphics = graphics or NeoGeoGraphics.from_regions(session.region)
    shots = [index for index, entry in enumerate(session.frames) if entry.get("shot")]
    from ..progress import ProgressReporter

    progress = ProgressReporter(len(shots), tr("Validation {session}: screenshots").format(session=session.path.name))
    checked = skipped = exact_shots = 0
    matched = total = 0
    worst: list[tuple[float, int]] = []
    for index in shots:
        progress.advance()
        if index - lag < 0 or not frames.has(index - lag):
            skipped += 1
            continue
        if limit is not None and checked >= limit:
            break
        expected = screenshot_rgb(session.screen(index))
        rendered = render_rgb(frames.frame(index - lag), graphics)
        if rendered.shape != expected.shape:
            raise ValueError(tr("Screen {width}x{height} differs from the 320x224 render").format(
                width=expected.shape[1], height=expected.shape[0]))
        same = np.all(rendered == expected, axis=-1)
        checked += 1
        matched += int(same.sum())
        total += same.size
        ratio = float(same.mean())
        if ratio == 1.0:
            exact_shots += 1
        else:
            worst.append((ratio, index + 1))
            if mismatch_dir is not None:
                from pathlib import Path
                from PIL import Image

                folder = Path(mismatch_dir)
                folder.mkdir(parents=True, exist_ok=True)
                Image.fromarray(np.concatenate([expected, rendered], axis=1)).save(
                    folder / f"mismatch_{index + 1:06d}.png")
    worst.sort()
    return {
        "status": "validated" if checked else "no_comparable_screenshots",
        "screenshots": len(shots),
        "screenshots_validated": checked,
        "screenshots_skipped_without_vram": skipped,
        "exact_screenshots": exact_shots,
        "exact_rgb_matches": matched,
        "screen_pixels": total,
        "worst": [{"frame": frame, "match": round(ratio, 6)} for ratio, frame in worst[:10]],
    }
