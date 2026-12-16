"""Sega Mega Drive / Genesis video (VDP 315-5313) decoding, derived from MAME 0.282 315_5313.cpp behaviour.

Validated pixel-perfect against MAME snapshots of Gods (see CLAUDE.md, "Mega Drive"). The VDP memories are save
state items of `:gen_vdp`: VRAM (64 KB as 32768 words), CRAM (64 colours), VSRAM (vertical scroll) and the
registers, read by the capture plugin at the end of each frame. MAME's screenshot of frame N shows the state at the
end of frame N - 2 (SCREENSHOT_LAG_FRAMES).

Unlike the arcade families, the graphics are not read from ROM: games copy (often decompress) the tiles they need
into the 64 KB VRAM, so tiles are identified by their pixels, not by a ROM code.

Not yet verified on a game: shadow / highlight mode, interlace mode 2, H32 (256 pixels), sprite masking and the per
line sprite limits (implemented as MAME documents them), raster effects (registers or CRAM changed mid-screen).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..i18n import tr

# Save state items captured by the plugin (family "megadrive")
ITEM_VRAM = "vram"
ITEM_CRAM = "cram"
ITEM_VSRAM = "vsram"
ITEM_REGS = "vdp_regs"
SESSION_ITEMS = (ITEM_VRAM, ITEM_CRAM, ITEM_VSRAM, ITEM_REGS)
# frame read written by the plugin: 1 if the display was on at any moment of the frame
DISPLAY_SEEN = "display_seen"
# frame read written by the plugin when the profile has sprite_owner: per sprite list entry, the game object
# (a RAM address, uint32 LE; 0 = unknown) that wrote it
SPRITE_OWNER = "sprite_owner"

SCREENSHOT_LAG_FRAMES = 2
VRAM_WORDS = 0x8000
TILE_COUNT = 0x800          # 2048 tiles of 32 bytes
CRAM_COLORS = 64
# 3-bit colour component -> 8-bit level, as MAME draws it (measured on Gods: one value per level on every screen)
CHANNEL_LEVELS = np.array([0, 52, 87, 116, 144, 172, 206, 255], np.uint8)
PLANE_SIZES = {0: 32, 1: 64, 2: 32, 3: 128}     # register 16 field -> cells (2 is invalid: treated as 32)


def decode_tiles(vram: np.ndarray) -> np.ndarray:
    """(2048, 8, 8) pens of the VRAM tiles: 8 rows of 2 words, 4 pixels per word, high nibble on the left."""
    return tile_pixels(np.asarray(vram, dtype=np.uint16).reshape(TILE_COUNT, 16))


def tile_pixels(words: np.ndarray) -> np.ndarray:
    """(n, 8, 8) pens of tiles given as (n, 16) words."""
    shifts = np.array([12, 8, 4, 0], np.uint16)
    pixels = (words[:, :, None] >> shifts) & 0x0F                     # (n, 16, 4)
    return pixels.reshape(len(words), 8, 8).astype(np.uint8)


def cram_rgb(cram: np.ndarray) -> np.ndarray:
    """(64, 3) colours of the CRAM words 0000BBB0GGG0RRR0."""
    words = np.asarray(cram, dtype=np.uint16)[:CRAM_COLORS]
    return np.stack([CHANNEL_LEVELS[(words >> shift) & 7] for shift in (1, 5, 9)], axis=-1)


@dataclass
class MegaDriveFrame:
    vram: np.ndarray        # uint16[VRAM_WORDS]
    cram: np.ndarray        # uint16[64]
    vsram: np.ndarray       # uint16[40+] (MAME keeps 64)
    regs: np.ndarray        # uint16[24+] VDP registers
    # True / False when the capture recorded whether the display was on at any moment of the frame (frame read
    # DISPLAY_SEEN): some games switch it off during the vertical blank only. None: register 1 at the frame end.
    display_seen: bool | None = None

    def reg(self, number: int) -> int:
        return int(self.regs[number]) & 0xFF

    @property
    def h40(self) -> bool:
        return bool(self.reg(12) & 0x01)

    @property
    def width(self) -> int:
        return 320 if self.h40 else 256

    @property
    def height(self) -> int:
        return 240 if self.reg(1) & 0x08 else 224

    @property
    def display_enabled(self) -> bool:
        if self.display_seen is not None:
            return self.display_seen
        return bool(self.reg(1) & 0x40)

    @property
    def shadow_highlight(self) -> bool:
        return bool(self.reg(12) & 0x08)

    @property
    def plane_cells(self) -> tuple[int, int]:
        size = self.reg(16)
        return PLANE_SIZES[size & 3], PLANE_SIZES[(size >> 4) & 3]

    @property
    def sprite_table(self) -> int:
        """Byte address of the sprite attribute table (bit 9 ignored in H40)."""
        mask = 0x7E if self.h40 else 0x7F
        return (self.reg(5) & mask) << 9


@dataclass
class Layer:
    pens: np.ndarray        # (h, w) int: palette * 16 + pixel, 0 = transparent
    high: np.ndarray        # (h, w) bool: priority bit of the tile / sprite


def _tile_layer(tiles: np.ndarray, entries: np.ndarray, rows: np.ndarray, columns: np.ndarray) -> Layer:
    """Pixels of name table `entries` at tile rows / columns (all arrays (h, w))."""
    entries = entries.astype(np.int32)
    rows = np.where(entries & 0x1000, 7 - rows, rows)
    columns = np.where(entries & 0x0800, 7 - columns, columns)
    pixels = tiles[entries & 0x07FF, rows, columns].astype(np.int32)
    pens = np.where(pixels != 0, ((entries >> 13) & 3) * 16 + pixels, 0)
    return Layer(pens, (entries & 0x8000) != 0)


def scroll_plane(frame: MegaDriveFrame, tiles: np.ndarray, which: int) -> Layer:
    """Plane A (which 0) or B (which 1) with horizontal (per screen / cell / line) and vertical (per screen or
    per 16 pixel column) scrolling."""
    vram = np.asarray(frame.vram, dtype=np.uint16)
    width, height = frame.width, frame.height
    base = ((frame.reg(2) & 0x38) << 10) if which == 0 else ((frame.reg(4) & 0x07) << 13)
    cells_w, cells_h = frame.plane_cells
    mode = frame.reg(11)
    ys = np.arange(height)
    xs = np.arange(width)
    hscroll_base = (frame.reg(13) & 0x3F) << 10
    hmode = mode & 3
    lines = {0: np.zeros_like(ys), 1: ys & 7, 2: ys & ~7, 3: ys}[hmode]
    hscroll = vram[(hscroll_base >> 1) + lines * 2 + which].astype(np.int32) & 0x3FF
    vsram = np.asarray(frame.vsram, dtype=np.uint16).astype(np.int32)
    if mode & 0x04:
        columns = np.minimum(xs // 16, 19)
        vscroll = vsram[columns * 2 + which] & 0x3FF
    else:
        vscroll = np.full(width, vsram[which] & 0x3FF)
    px = (xs[None, :] - hscroll[:, None]) & (cells_w * 8 - 1)
    py = (ys[:, None] + vscroll[None, :]) & (cells_h * 8 - 1)
    entries = vram[(base >> 1) + (py >> 3) * cells_w + (px >> 3)]
    return _tile_layer(tiles, entries, py & 7, px & 7)


def window_area(frame: MegaDriveFrame) -> np.ndarray:
    """(h, w) bool: where the window plane replaces plane A (registers 17 and 18)."""
    width, height = frame.width, frame.height
    horizontal, vertical = frame.reg(17), frame.reg(18)
    split_x = (horizontal & 0x1F) * 16
    split_y = (vertical & 0x1F) * 8
    xs = np.arange(width)
    ys = np.arange(height)
    in_x = xs >= split_x if horizontal & 0x80 else xs < split_x
    in_y = ys >= split_y if vertical & 0x80 else ys < split_y
    return in_y[:, None] | in_x[None, :]


def window_plane(frame: MegaDriveFrame, tiles: np.ndarray) -> Layer:
    """The window plane: not scrolled, 64 cells wide in H40 and 32 in H32."""
    vram = np.asarray(frame.vram, dtype=np.uint16)
    base = ((frame.reg(3) & 0x3C) << 10) if frame.h40 else ((frame.reg(3) & 0x3E) << 10)
    cells_w = 64 if frame.h40 else 32
    ys = np.arange(frame.height)[:, None]
    xs = np.arange(frame.width)[None, :]
    entries = vram[(base >> 1) + (ys >> 3) * cells_w + (xs >> 3)]
    return _tile_layer(tiles, entries, np.broadcast_to(ys & 7, entries.shape), np.broadcast_to(xs & 7, entries.shape))


@dataclass
class Sprite:
    index: int
    x: int                  # screen x (raw value - 128)
    y: int                  # screen y (raw value - 128)
    raw_x: int
    cells_w: int
    cells_h: int
    attr: int               # priority, palette, flips, first tile

    @property
    def tile(self) -> int:
        return self.attr & 0x07FF

    @property
    def palette(self) -> int:
        return (self.attr >> 13) & 3

    @property
    def high(self) -> bool:
        return bool(self.attr & 0x8000)

    @property
    def flip_x(self) -> bool:
        return bool(self.attr & 0x0800)

    @property
    def flip_y(self) -> bool:
        return bool(self.attr & 0x1000)


def sprite_list(frame: MegaDriveFrame) -> list[Sprite]:
    """Sprites in drawing priority order (first = on top): the link chain from sprite 0 (80 in H40, 64 in H32)."""
    vram = np.asarray(frame.vram, dtype=np.uint16)
    base = frame.sprite_table >> 1
    limit = 80 if frame.h40 else 64
    result: list[Sprite] = []
    index, seen = 0, set()
    while index not in seen and len(result) < limit:
        seen.add(index)
        words = [int(word) for word in vram[base + index * 4:base + index * 4 + 4]]
        if len(words) < 4:
            break
        size = words[1] >> 8
        result.append(Sprite(index, (words[3] & 0x1FF) - 128, (words[0] & 0x3FF) - 128, words[3] & 0x1FF,
                             ((size >> 2) & 3) + 1, (size & 3) + 1, words[2]))
        index = words[1] & 0x7F
        if index == 0 or index >= limit:
            break
    return result


def sprite_pixels(sprite: Sprite, tiles: np.ndarray) -> np.ndarray:
    """(cells_h * 8, cells_w * 8) pens of a sprite: tiles numbered down the columns, flips on the whole sprite."""
    columns = []
    for column in range(sprite.cells_w):
        cells = [tiles[(sprite.tile + column * sprite.cells_h + row) & 0x07FF] for row in range(sprite.cells_h)]
        columns.append(np.concatenate(cells, axis=0))
    image = np.concatenate(columns, axis=1)
    if sprite.flip_x:
        image = image[:, ::-1]
    if sprite.flip_y:
        image = image[::-1, :]
    return image


def sprite_layer(frame: MegaDriveFrame, tiles: np.ndarray) -> Layer:
    """Sprites, line by line with the hardware limits: 20 sprites and 320 pixels per line in H40 (16 / 256 in H32);
    a sprite at raw x 0 hides the following (lower) sprites on its lines once another sprite was found there."""
    width, height = frame.width, frame.height
    pens = np.zeros((height, width), np.int32)
    high = np.zeros((height, width), bool)
    sprites = sprite_list(frame)
    images = {}
    max_sprites = 20 if frame.h40 else 16
    max_pixels = width
    for line in range(height):
        found = 0
        budget = max_pixels
        masked = False
        row_pens = pens[line]
        row_high = high[line]
        drawn = np.zeros(width, bool)
        for sprite in sprites:
            top = sprite.y
            if not top <= line < top + sprite.cells_h * 8:
                continue
            if found >= max_sprites or budget <= 0:
                break
            if sprite.raw_x == 0 and found > 0:
                masked = True
            found += 1
            pixels_wide = min(sprite.cells_w * 8, budget)
            budget -= sprite.cells_w * 8
            if masked:
                continue
            image = images.get(sprite.index)
            if image is None:
                image = images[sprite.index] = sprite_pixels(sprite, tiles)
            source = image[line - top, :pixels_wide]
            xs = sprite.x + np.arange(pixels_wide)
            keep = (source != 0) & (xs >= 0) & (xs < width)
            keep[keep] &= ~drawn[xs[keep]]             # the first sprite drawn on a pixel stays on top
            row_pens[xs[keep]] = sprite.palette * 16 + source[keep]
            row_high[xs[keep]] = sprite.high
            drawn[xs[keep]] = True
    return Layer(pens, high)


def render_pens(frame: MegaDriveFrame, tiles: np.ndarray | None = None) -> np.ndarray:
    """(height, width) CRAM indices: backdrop, B low, A low, sprites low, B high, A high, sprites high."""
    if tiles is None:
        tiles = decode_tiles(frame.vram)
    backdrop = frame.reg(7) & 0x3F
    pens = np.full((frame.height, frame.width), backdrop, np.int32)
    if not frame.display_enabled:
        return pens
    plane_b = scroll_plane(frame, tiles, 1)
    plane_a = scroll_plane(frame, tiles, 0)
    window = window_area(frame)
    if window.any():
        win = window_plane(frame, tiles)
        plane_a.pens = np.where(window, win.pens, plane_a.pens)
        plane_a.high = np.where(window, win.high, plane_a.high)
    sprites = sprite_layer(frame, tiles)
    for high in (False, True):
        for layer in (plane_b, plane_a, sprites):
            mask = (layer.pens != 0) & (layer.high == high)
            pens[mask] = layer.pens[mask]
    return pens


def render_rgb(frame: MegaDriveFrame, tiles: np.ndarray | None = None) -> np.ndarray:
    return cram_rgb(frame.cram)[render_pens(frame, tiles)]


# ------------------------------------------------------------------------------------------------- sessions
class MegaDriveSessionFrames:
    """Frame states of a spritegrab session of a Mega Drive game (`frame_items` captured by the plugin)."""

    def __init__(self, session):
        missing = [tag for tag in SESSION_ITEMS if not session.has_item(tag)]
        if missing:
            raise ValueError(tr("The session {session} lacks the Mega Drive data: {items}").format(
                session=session.path.name, items=', '.join(missing)))
        self.session = session
        self.items = {tag: session.item_frames(tag) for tag in SESSION_ITEMS}
        # captures made before the plugin recorded it have no DISPLAY_SEEN: register 1 decides, as before
        reads = {read["tag"] for read in session.manifest.get("frame_reads", [])}
        self.display_seen = session.read_frames(DISPLAY_SEEN)[:, 0] if DISPLAY_SEEN in reads else None
        self.sprite_owners = session.read_frames(SPRITE_OWNER) if SPRITE_OWNER in reads else None

    def has(self, index: int) -> bool:
        """True if frame index (0 = frame 1) has its VRAM saved (sparse captures keep 1 frame every N)."""
        from ..session import share_has_frame

        return all(share_has_frame(frames, index) for frames in self.items.values())

    def owners(self, index: int) -> np.ndarray | None:
        """Game object of every sprite list entry in frame `index` (0 = unknown), None without the data."""
        if self.sprite_owners is None:
            return None
        return np.asarray(self.sprite_owners[index]).view("<u4")

    def frame(self, index: int) -> MegaDriveFrame:
        words = lambda tag: np.asarray(self.items[tag][index]).view("<u2")
        seen = None if self.display_seen is None else bool(self.display_seen[index])
        return MegaDriveFrame(words(ITEM_VRAM), words(ITEM_CRAM), words(ITEM_VSRAM), words(ITEM_REGS), seen)


def screenshot_rgb(argb: np.ndarray) -> np.ndarray:
    argb = np.asarray(argb, dtype=np.uint32)
    return np.stack([(argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF], axis=-1).astype(np.uint8)


def validate_session(session, limit: int | None = None, mismatch_dir=None,
                     lag: int = SCREENSHOT_LAG_FRAMES) -> dict:
    """Render the state SCREENSHOT_LAG_FRAMES before every screenshot (when its VRAM was saved) and compare it
    pixel by pixel with MAME's screen."""
    frames = MegaDriveSessionFrames(session)
    shots = [index for index, entry in enumerate(session.frames) if entry.get("shot")]
    from ..progress import ProgressReporter

    progress = ProgressReporter(len(shots), tr("Validation {session}: screenshots").format(session=session.path.name))
    checked = skipped = exact_shots = size_mismatch = 0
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
        rendered = render_rgb(frames.frame(index - lag))
        if rendered.shape != expected.shape:
            # the screen mode changed (e.g. H32 title, H40 game): MAME's visible area follows it a frame later
            size_mismatch += 1
            continue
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
        "screenshots_skipped_screen_size": size_mismatch,
        "exact_screenshots": exact_shots,
        "exact_rgb_matches": matched,
        "screen_pixels": total,
        "worst": [{"frame": frame, "match": round(ratio, 6)} for ratio, frame in worst[:10]],
    }
