"""Capcom CPS-1 video decoding, derived from MAME 0.282 cps1_v.cpp (BSD-3-Clause, Paul Leaman).

The CPS-1 shares the CPS-2 graphics: the same tile layouts, the same three scroll maps in the graphics RAM, the same
12-bit colours with brightness (MAME's palette device gives them ready). What changes:

- the sprite list is in the graphics RAM, and the driver copies it at every vblank (`m_buffered_obj`, a save item
  the capture plugin reads at every frame): entries of 4 words x, y, code, attribute, the first one on top, the
  table ends at an attribute 0xFFxx;
- every game has its CPS-B board (which registers hold the layer control, the four priority masks and the palette
  control, which bits enable each layer) and its graphics ROM bank mapper (which tile codes each layer may use, out of
  range = transparent tile): families/cps1_games.json, generated from MAME by tools/make_cps1_configs.py;
- layer order: four 2-bit fields of the layer control (0 = sprites); the pens of the layer just below the sprites
  whose bit is set in the priority mask of their tile group are drawn over the sprites;
- background pen 0xBFF;
- two star fields (Forgotten Worlds, Lost Worlds, Strider, the CPS Changer Street Fighter Zero), drawn over the
  background and under every layer: dots from the "stars" ROM region, scrolled by CPS-A registers 0x18-0x1E, with
  colours that cycle every 16 frames (`render_stars`).

Validated pixel-perfect on Final Fight (ffight): the screenshot of frame N shows the sprite list, graphics RAM and
CPS-A / CPS-B registers of the end of frame N - 1 and the palette of frame N.
Star field validated pixel-perfect on Forgotten Worlds (forgottna attract: 40 screenshots, stars in 31, colour cycle
in different phases) and Strider (40, stars in 2); the colour cycle uses the screen frame number (the plugin records
"frame_number_offset", -1: MAME counts the frames from 0).
Flip screen (bit 15 of the CPS-A video control, the "Flip Screen" DIP switch) is not reproduced: the screenshots
with it are left out of the validation and reported (`flip_screen`), and the animations warn about it.
Not handled yet: the bootleg corrections (`kludge`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..i18n import N_
from . import capcom_cps2 as cps2

CONFIG_FILE = "cps1_games.json"
SCREEN_ORIGIN_X = cps2.SCREEN_ORIGIN_X
SCREEN_ORIGIN_Y = cps2.SCREEN_ORIGIN_Y
TRANSPARENT = cps2.TRANSPARENT
BACKGROUND_PEN = 0xBFF
OBJECT_SIZE = 0x800
SPRITE_LIST_ITEM = "buffered_obj"
SESSION_ITEMS = (SPRITE_LIST_ITEM,)
# State of the end of frame N - 1 is on the screenshot of frame N; the palette is the one of frame N.
STATE_LAG_FRAMES = 1
PALETTE_LAG_FRAMES = 0
VIDEO_CONTROL = 0x22            # CPS-A byte offset
FLIP_SCREEN = 0x8000
STARS_REGION = ":stars"
STARS_COUNT = 0x1000            # MAME m_stars_rom_size / 2: the first 0x4000 bytes, 8 per dot pair
STARS_SCROLL = {1: (0x18, 0x1A), 2: (0x1C, 0x1E)}   # CPS-A byte offsets of x, y
STARS_PEN = {1: 0x800, 2: 0xA00}
STARS_ROM_BYTE = {1: 0, 2: 4}
GFX_SHIFT = {"sprites": 1, "scroll1": 0, "scroll2": 1, "scroll3": 3}
LAYER_GFX = {1: "scroll1", 2: "scroll2", 3: "scroll3"}


@dataclass(frozen=True)
class Cps1Config:
    """CPS-B registers (byte offsets) and graphics ROM mapper of one game."""

    setname: str
    layer_control: int
    priority: tuple[int, int, int, int]
    palette_control: int
    layer_enable: tuple[int, int, int, int, int]
    bank_sizes: tuple[int, int, int, int]
    ranges: tuple[tuple[frozenset, int, int, int], ...]
    kludge: int

    @property
    def supported(self) -> bool:
        return self.kludge == 0


def config_file() -> Path:
    from ..paths import APP_DIR

    return APP_DIR / "families" / CONFIG_FILE


@lru_cache(maxsize=None)
def _configs(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def game_config(setname: str, parent: str | None = None, path: Path | None = None) -> Cps1Config:
    data = _configs(str(path or config_file()))
    name = setname if setname in data["games"] else parent
    if not name or name not in data["games"]:
        raise KeyError(f"No CPS-1 configuration for {setname}")
    game = data["games"][name]
    board = data["boards"][game["board"]]
    mapper = data["mappers"][game["mapper"]]
    return Cps1Config(
        setname=name,
        layer_control=board["layer_control"],
        priority=tuple(board["priority"]),
        palette_control=board["palette_control"],
        layer_enable=tuple(board["layer_enable"]),
        bank_sizes=tuple(mapper["bank_sizes"]),
        ranges=tuple((frozenset(r["types"]), r["start"], r["end"], r["bank"]) for r in mapper["ranges"]),
        kludge=game["kludge"],
    )


def map_codes(config: Cps1Config, kind: str, codes) -> np.ndarray:
    """MAME's gfxrom_bank_mapper: the ROM tile of each code of a layer, -1 when the code is out of the layer's
    ranges (drawn as a transparent tile)."""
    shift = GFX_SHIFT[kind]
    shifted = np.asarray(codes, dtype=np.int64) << shift
    result = np.full(shifted.shape, -1, dtype=np.int64)
    done = np.zeros(shifted.shape, dtype=bool)
    for types, start, end, bank in config.ranges:
        if kind not in types:
            continue
        inside = ~done & (shifted >= start) & (shifted <= end)   # the first range of the layer decides
        if inside.any():
            done |= inside
            base = sum(config.bank_sizes[:bank])
            size = config.bank_sizes[bank]
            result[inside] = (base + (shifted[inside] & (size - 1))) >> shift
    return result


_CODE_CACHE: dict[tuple[str, str, int], int] = {}


def map_code(config: Cps1Config, kind: str, code: int) -> int:
    """map_codes for one code (cached: the sprite lists repeat the same codes frame after frame)."""
    key = (config.setname, kind, code)
    mapped = _CODE_CACHE.get(key)
    if mapped is None:
        mapped = _CODE_CACHE[key] = int(map_codes(config, kind, code))
    return mapped


@lru_cache(maxsize=None)
def code_table(config: Cps1Config, kind: str) -> np.ndarray:
    """map_codes of every 16-bit code of a layer, computed once per game: a lookup per pixel afterwards."""
    return map_codes(config, kind, np.arange(0x10000, dtype=np.int64))


@dataclass(frozen=True)
class LayerPens:
    pens: np.ndarray     # (h, w) uint8, 15 = transparent
    color: np.ndarray    # (h, w) palette colour (16 pens each)
    group: np.ndarray    # (h, w) tile group 0-3 (priority mask)


def layer_pens(graphics: cps2.Cps2TileGraphics, config: Cps1Config, gfxram: np.ndarray, cps_a_regs: np.ndarray,
               layer: int, width: int, height: int) -> LayerPens:
    view = cps2.tilemap_view(gfxram, cps_a_regs, layer, width, height)
    code = code_table(config, LAYER_GFX[layer])[view.code - cps2.TILEMAP_CODE_OFFSET[layer]]
    pens = np.full((height, width), TRANSPARENT, dtype=np.uint8)
    for gfx_set, decoded in enumerate(cps2.tilemap_decoded_sets(graphics, layer)):
        valid = (code >= 0) & (code < len(decoded)) & (view.gfx_set == gfx_set)
        if valid.any():
            pens[valid] = decoded[code[valid], view.pixel_y[valid], view.pixel_x[valid]]
    color = cps2.TILEMAP_COLOR_BASE[layer] + (view.attr & 0x1F).astype(np.int64)
    group = ((view.attr >> 7) & 3).astype(np.int64)
    return LayerPens(pens, color, group)


@dataclass(frozen=True)
class Cps1Sprite:
    index: int
    x: int
    y: int
    code: int       # before the bank mapper
    attr: int


def sprite_list(objects: np.ndarray) -> list[Cps1Sprite]:
    """Entries of the buffered sprite list (save item: little-endian words) up to the end marker."""
    words = np.asarray(objects, dtype=np.uint8).view("<u2").tolist()     # Python ints once
    sprites = []
    for index in range(len(words) // 4):
        x, y, code, attr = words[index * 4:index * 4 + 4]
        if attr & 0xFF00 == 0xFF00:
            break
        sprites.append(Cps1Sprite(index, x, y, code, attr))
    return sprites


def sprite_tiles(sprite: Cps1Sprite, code: int) -> list[tuple[int, int, int]]:
    """(ROM tile, screen x, screen y) of every 16x16 tile of a sprite block (MAME cps1_render_sprites)."""
    attr = sprite.attr
    if not attr & 0xFF00:
        return [(code, (sprite.x & 0x1FF) - SCREEN_ORIGIN_X, (sprite.y & 0x1FF) - SCREEN_ORIGIN_Y)]
    nx, ny = ((attr >> 8) & 0x0F) + 1, ((attr >> 12) & 0x0F) + 1
    flipx, flipy = bool(attr & 0x20), bool(attr & 0x40)
    tiles = []
    for nys in range(ny):
        for nxs in range(nx):
            column = nx - 1 - nxs if flipx else nxs
            row = ny - 1 - nys if flipy else nys
            tile = (code & ~0x0F) + ((code + column) & 0x0F) + 0x10 * row
            tiles.append((tile, ((sprite.x + nxs * 16) & 0x1FF) - SCREEN_ORIGIN_X,
                          ((sprite.y + nys * 16) & 0x1FF) - SCREEN_ORIGIN_Y))
    return tiles


WRAP = 0x200                                  # sprite coordinates wrap at 512 pixels
WRAP_X = WRAP - SCREEN_ORIGIN_X               # a tile at or past these (screen coordinates) shows at the other side
WRAP_Y = WRAP - SCREEN_ORIGIN_Y


def unwrapped_tiles(tiles: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """The tiles of one sprite block (sprite_tiles) as one piece: MAME wraps every tile at 512 pixels, so a block
    that crosses the wrap point has tiles at both sides of the screen. Unwrapped from the first tile, then moved
    512 pixels back if it reaches past the wrap point (where its visible part is drawn at the left / top)."""
    _, x0, y0 = tiles[0]
    out = [(tile, x0 + (x - x0 + WRAP // 2) % WRAP - WRAP // 2, y0 + (y - y0 + WRAP // 2) % WRAP - WRAP // 2)
           for tile, x, y in tiles]
    dx = -WRAP if max(x for _, x, _ in out) >= WRAP_X else 0
    dy = -WRAP if max(y for _, _, y in out) >= WRAP_Y else 0
    if dx or dy:
        out = [(tile, x + dx, y + dy) for tile, x, y in out]
    return out


def sprite_pens(graphics: cps2.Cps2TileGraphics, config: Cps1Config, objects: np.ndarray, width: int,
                height: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pen, palette colour and owning entry of the topmost opaque sprite pixel (the first entry wins, like MAME's
    priority bitmap); pixels without sprites have pen 15 and entry -1."""
    pens = np.full((height, width), TRANSPARENT, dtype=np.uint8)
    color = np.zeros((height, width), dtype=np.int64)
    owner = np.full((height, width), -1, dtype=np.int64)
    tiles = graphics.scroll2   # the 16x16 layout of the sprites
    for sprite in reversed(sprite_list(objects)):   # last entry first: earlier ones overwrite it
        code = map_code(config, "sprites", sprite.code)
        if code < 0:
            continue
        flipx, flipy = bool(sprite.attr & 0x20), bool(sprite.attr & 0x40)
        for tile, sx, sy in sprite_tiles(sprite, code):
            if tile >= len(tiles) or sx >= width or sy >= height or sx <= -16 or sy <= -16:
                continue
            image = tiles[tile]
            if flipx:
                image = image[:, ::-1]
            if flipy:
                image = image[::-1, :]
            x0, y0 = max(sx, 0), max(sy, 0)
            x1, y1 = min(sx + 16, width), min(sy + 16, height)
            part = image[y0 - sy:y1 - sy, x0 - sx:x1 - sx]
            opaque = part != TRANSPARENT
            pens[y0:y1, x0:x1][opaque] = part[opaque]
            color[y0:y1, x0:x1][opaque] = sprite.attr & 0x1F
            owner[y0:y1, x0:x1][opaque] = sprite.index
    return pens, color, owner


def enabled_layers(config: Cps1Config, layer_control: int, video_control: int) -> dict[int, bool]:
    return {
        1: bool(layer_control & config.layer_enable[0]),
        2: bool(layer_control & config.layer_enable[1] and video_control & 4),
        3: bool(layer_control & config.layer_enable[2] and video_control & 8),
    }


def flip_screen(cps_a_regs: np.ndarray) -> bool:
    """The whole picture is turned by 180 degrees (MAME flip_screen_set(videocontrol & 0x8000))."""
    return bool(int(np.asarray(cps_a_regs, dtype=np.uint8).view(">u2")[VIDEO_CONTROL // 2]) & FLIP_SCREEN)


def flipped_samples(session) -> int:
    """How many sampled CPS-A register blocks of a session have the flip screen on."""
    try:
        _, cps_a = session.sampled_share_frames(":cps_a_regs")
    except KeyError:
        return 0
    return sum(flip_screen(cps_a[index]) for index in range(len(cps_a)))


FLIP_WARNING = N_("{session}: the screen is flipped in {count} samples (Flip Screen DIP switch on): Arcadeology "
                  "does not reproduce it; set Flip Screen to Off in the MAME DIP switches and capture again")


def star_dots(stars_rom: np.ndarray, field: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """x, y (before scrolling) and colour byte of the dots of star field 1 or 2 (MAME cps1_render_stars)."""
    offs = np.arange(STARS_COUNT)
    col = np.asarray(stars_rom, dtype=np.uint8)[8 * offs + STARS_ROM_BYTE[field]].astype(np.int64)
    keep = (col & 0x1F) != 0x0F
    offs, col = offs[keep], col[keep]
    return (offs // 256) * 32 + (col & 0x1F), offs % 256, col


def render_stars(out: np.ndarray, stars_rom: np.ndarray, config: Cps1Config, layer_control: int,
                 regs_a: np.ndarray, palette: np.ndarray, frame_number: int) -> None:
    """Draw the enabled star fields into the screen (field 2 first, field 1 over it), like MAME: the dot of offset
    offs is at x = offs / 256 * 32 + (colour & 0x1F) - scroll x (9 bits), y = offs % 256 - scroll y (8 bits); its
    pen cycles through 16 (15 if colour bit 7) steps, one every 16 frames."""
    height, width = out.shape
    for field, mask in ((2, config.layer_enable[4]), (1, config.layer_enable[3])):
        if not layer_control & mask:
            continue
        x, y, col = star_dots(stars_rom, field)
        scroll_x, scroll_y = (int(regs_a[offset // 2]) for offset in STARS_SCROLL[field])
        sx = ((x - scroll_x) & 0x1FF) - SCREEN_ORIGIN_X
        sy = ((y - scroll_y) & 0xFF) - SCREEN_ORIGIN_Y
        step = (frame_number // 16) % np.where(col & 0x80, 15, 16)
        pen = STARS_PEN[field] + ((col & 0xE0) >> 1) + step
        inside = (sx >= 0) & (sx < width) & (sy >= 0) & (sy < height)
        out[sy[inside], sx[inside]] = palette[pen[inside]] | 0xFF000000


def render_frame(graphics: cps2.Cps2TileGraphics, config: Cps1Config, gfxram: np.ndarray, cps_a_regs: np.ndarray,
                 cps_b_regs: np.ndarray, objects: np.ndarray, palette: np.ndarray, width: int = 384,
                 height: int = 224, stars_rom: np.ndarray | None = None, frame_number: int = 0) -> np.ndarray:
    """The visible screen as ARGB (MAME 0.282 screen_update_cps1 without flip screen). The star fields are drawn
    only with the "stars" ROM region, as in MAME."""
    regs_a = np.asarray(cps_a_regs, dtype=np.uint8).view(">u2")
    regs_b = np.asarray(cps_b_regs, dtype=np.uint8).view(">u2")
    layer_control = int(regs_b[config.layer_control // 2])
    enabled = enabled_layers(config, layer_control, int(regs_a[0x22 // 2]))
    masks = np.array([int(regs_b[offset // 2]) if offset >= 0 else 0 for offset in config.priority], dtype=np.int64)
    out = np.full((height, width), int(palette[BACKGROUND_PEN]) | 0xFF000000, dtype=np.uint32)
    if stars_rom is not None:
        render_stars(out, stars_rom, config, layer_control, regs_a, palette, frame_number)
    layers = {layer: layer_pens(graphics, config, gfxram, cps_a_regs, layer, width, height)
              for layer in (1, 2, 3) if enabled[layer]}
    order = [(layer_control >> shift) & 3 for shift in (6, 8, 10, 12)]
    for position, layer in enumerate(order):
        if layer == 0:
            pens, color, _ = sprite_pens(graphics, config, objects, width, height)
            visible = pens != TRANSPARENT
            below = order[position - 1] if position > 0 else 0
            if below in layers:      # the "high" pens of the layer just below cover the sprites
                under = layers[below]
                visible &= ((masks[under.group] >> under.pens.astype(np.int64)) & 1) == 0
            out[visible] = palette[(color * 16 + pens)[visible]] | 0xFF000000
        elif layer in layers:
            current = layers[layer]
            opaque = current.pens != TRANSPARENT
            out[opaque] = palette[(current.color * 16 + current.pens)[opaque]] | 0xFF000000
    return out


class Cps1SessionFrames:
    """CPS-1 state of a captured session: sprite list and CPS-B registers per frame, graphics RAM and CPS-A
    registers at the sampled frames, palette per frame."""

    def __init__(self, session, config: Cps1Config | None = None):
        self.session = session
        manifest = session.manifest
        self.config = config or game_config(manifest["setname"], manifest.get("parent"))
        self.objects = session.item_frames(SPRITE_LIST_ITEM)
        self.cps_b = session.share_frames(":cps_b_regs")
        frames, self.gfxram = session.sampled_share_frames(":gfxram")
        _, self.cps_a = session.sampled_share_frames(":cps_a_regs")
        self.sample_index = {int(frame) - 1: index for index, frame in enumerate(frames)}

    def has(self, index: int) -> bool:
        """Frame index (0 = frame 1) whose whole state was saved."""
        from ..session import share_has_frame

        return index in self.sample_index and share_has_frame(self.objects, index)

    def palette(self, index: int) -> np.ndarray:
        return self.session.palettes[self.session.frames[index]["pal"]]

    def render(self, index: int, palette_index: int | None = None) -> np.ndarray:
        """State of frame index `index`, palette (and star colour cycle) of frame index `palette_index`."""
        sample = self.sample_index[index]
        screen = self.session.manifest["screen"]
        shown = index if palette_index is None else palette_index
        return render_frame(self.graphics, self.config, self.gfxram[sample], self.cps_a[sample], self.cps_b[index],
                            self.objects[index], self.palette(shown), screen["width"], screen["height"],
                            self.stars_rom, screen.get("frame_number_offset", 0) + shown + 1)

    @property
    def stars_rom(self) -> np.ndarray | None:
        """The "stars" ROM region (only the games with a star field have it)."""
        if not hasattr(self, "_stars_rom"):
            try:
                self._stars_rom = self.session.region(STARS_REGION)
            except KeyError:
                self._stars_rom = None
        return self._stars_rom

    @property
    def graphics(self) -> cps2.Cps2TileGraphics:
        if not hasattr(self, "_graphics"):
            self._graphics = cps2.decode_tile_graphics(self.session.region(cps2.GFX_REGION))
        return self._graphics


def validate_session(session, limit: int | None = None, mismatch_dir=None) -> dict:
    """Render the state of the frame before every screenshot and compare it pixel by pixel with MAME's screen."""
    from ..i18n import tr
    from ..progress import ProgressReporter

    frames = Cps1SessionFrames(session)
    shots = [index for index, entry in enumerate(session.frames) if entry.get("shot")]
    progress = ProgressReporter(len(shots), tr("Validation {session}: screenshots").format(session=session.path.name))
    checked = skipped = flipped = exact_shots = matched = total = 0
    worst: list[tuple[float, int]] = []
    for index in shots:
        progress.advance()
        state = index - STATE_LAG_FRAMES
        if state < 0 or not frames.has(state):
            skipped += 1
            continue
        if flip_screen(frames.cps_a[frames.sample_index[state]]):
            flipped += 1          # not reproduced: left out, reported
            continue
        if limit is not None and checked >= limit:
            break
        expected = np.asarray(session.screen(index), dtype=np.uint32) & 0xFFFFFF
        rendered = frames.render(state, index - PALETTE_LAG_FRAMES) & 0xFFFFFF
        same = rendered == expected.reshape(rendered.shape)
        checked += 1
        matched += int(same.sum())
        total += same.size
        ratio = float(same.mean())
        if ratio == 1.0:
            exact_shots += 1
        else:
            worst.append((ratio, index + 1))
            if mismatch_dir is not None:
                from PIL import Image

                from .sega_megadrive import screenshot_rgb

                folder = Path(mismatch_dir)
                folder.mkdir(parents=True, exist_ok=True)
                Image.fromarray(np.concatenate([screenshot_rgb(expected.reshape(rendered.shape)),
                                                screenshot_rgb(rendered)], axis=1)).save(
                    folder / f"mismatch_{index + 1:06d}.png")
    worst.sort()
    if flipped:
        print(tr(FLIP_WARNING).format(session=session.path.name, count=flipped))
    return {
        "status": "validated" if checked else "no_comparable_screenshots",
        "screenshots": len(shots),
        "screenshots_validated": checked,
        "screenshots_skipped_without_state": skipped,
        "flip_screen": flipped,
        "exact_screenshots": exact_shots,
        "exact_rgb_matches": matched,
        "screen_pixels": total,
        "worst": [{"frame": frame, "match": round(ratio, 6)} for ratio, frame in worst[:10]],
    }


GROUPING_GRID = "grid"
GROUPING_CONTACT = "contact"
GROUPINGS = (GROUPING_GRID, GROUPING_CONTACT)


class Cps1Board:
    """The CPS-2 decoder interface used by the shared CPS sheet pipeline (pysg cps2, cps2_tilemaps), for one CPS-1
    game: same layouts and scroll maps, codes through the game's bank mapper, the game's CPS-B layer control."""

    family = "cps1"
    GFX_REGION = cps2.GFX_REGION
    SPRITE_LAYOUT = cps2.SPRITE_LAYOUT
    SCROLL1_LAYOUT = cps2.SCROLL1_LAYOUT
    SCROLL1_RIGHT_LAYOUT = cps2.SCROLL1_RIGHT_LAYOUT
    SCROLL3_LAYOUT = cps2.SCROLL3_LAYOUT
    Cps2TileGraphics = cps2.Cps2TileGraphics
    TRANSPARENT = cps2.TRANSPARENT
    COLOR_GRANULARITY = cps2.COLOR_GRANULARITY
    TILEMAP_LAYERS = cps2.TILEMAP_LAYERS
    TILEMAP_TILE_SIZE = cps2.TILEMAP_TILE_SIZE
    TILEMAP_COLOR_BASE = cps2.TILEMAP_COLOR_BASE
    TILEMAP_CODE_OFFSET = {1: 0, 2: 0, 3: 0}     # codes are ROM tiles after the bank mapper
    TILEMAP_LAG_FRAMES = STATE_LAG_FRAMES
    SPRITE_LAG_FRAMES = STATE_LAG_FRAMES
    OUT_OF_RANGE = 1 << 30                       # mapped code of out of range tiles: beyond every decoded set
    tilemap_decoded_sets = staticmethod(cps2.tilemap_decoded_sets)

    def __init__(self, config: Cps1Config, grouping: str = GROUPING_GRID, linked: dict[int, int] | None = None):
        self.config = config
        self.grouping = grouping
        self.linked = linked or {}
        self.LAYER_CONTROL_OFFSET = config.layer_control

    def enabled_tilemap_layers(self, layer_control: int, video_control: int) -> dict[int, bool]:
        return enabled_layers(self.config, layer_control, video_control)

    def tilemap_view(self, gfxram, cps_a_regs, layer: int, width: int, height: int) -> cps2.Cps2TilemapView:
        view = cps2.tilemap_view(gfxram, cps_a_regs, layer, width, height)
        code = code_table(self.config, LAYER_GFX[layer])[view.code - cps2.TILEMAP_CODE_OFFSET[layer]]
        code[code < 0] = self.OUT_OF_RANGE
        return cps2.Cps2TilemapView(code, view.attr, view.gfx_set, view.pixel_x, view.pixel_y)

    # Code of a fully transparent ROM tile, set by the sheet pipeline once the graphics are decoded: it fills the
    # holes of the grid of a grouped object. None = no grouping (one descriptor per entry).
    empty_code: int | None = None

    fixer = None                            # sprite_fixes.SpriteFixer: the corrections made by the user
    poses: "PoseSplitter | None" = None     # contact grouping: splits overlapping characters (see learn_poses)

    def learn_poses(self, frames, nonempty, width: int, height: int) -> None:
        """First pass over the sprite lists to be read: the poses seen alone (PoseSplitter)."""
        self.poses, fixer, self.fixer = None, self.fixer, None
        poses = PoseSplitter(lambda tile: bool(nonempty[tile % len(nonempty)]), width, height)
        for objects in frames:
            poses.learn(self._object_groups(objects))
        self.poses, self.fixer = poses, fixer

    def iter_sprite_objects(self, objects) -> list[cps2.Cps2Sprite]:
        """The sprite list as CPS-2 sprite descriptors (ROM tile codes in screen order, x / y with the screen
        origin like CPS-2). With `empty_code`, the entries of one object are joined (group_entries)."""
        return [self._descriptor(group) for group in self._object_groups(objects)]

    def sprite_objects(self, objects) -> list[tuple[cps2.Cps2Sprite, list]]:
        """iter_sprite_objects with the group of sprite list entries of each object."""
        return [(self._descriptor(group), group) for group in self._object_groups(objects)]

    def _object_groups(self, objects) -> list:
        entries = []
        for sprite in sprite_list(objects):
            if not (sprite.x or sprite.y or sprite.code or sprite.attr):
                continue
            code = map_code(self.config, "sprites", sprite.code)
            if code >= 0:
                entries.append((sprite, unwrapped_tiles(sprite_tiles(sprite, code))))
        if self.empty_code is None:
            return [[entry] for entry in entries]
        groups = group_entries(entries, self.grouping, self.linked)
        if self.poses is not None:
            groups = self.poses.split(groups)
        return self.fixer.apply(groups) if self.fixer is not None else groups

    def _descriptor(self, group) -> cps2.Cps2Sprite:
        return object_descriptor(group, self.empty_code)


def object_descriptor(group, empty_code: int, mask: int = 0x1FF) -> cps2.Cps2Sprite:
    """The entries of one object as a sprite descriptor: a grid of tiles (holes = `empty_code`) or tiles at pixel
    offsets. `mask`: the bits of the sprite coordinates."""
    first = group[0][0]
    attr = first.attr
    tiles = [tile for _, entry_tiles in group for tile in entry_tiles]
    parts = ()
    if len(group) == 1:
        width, height = (((attr >> 8) & 0x0F) + 1, ((attr >> 12) & 0x0F) + 1) if attr & 0xFF00 else (1, 1)
        codes = tuple(tile for tile, _, _ in tiles)
        left, top = tiles[0][1], tiles[0][2]
    else:
        left = min(x for _, x, _ in tiles)
        top = min(y for _, _, y in tiles)
        width = (max(x for _, x, _ in tiles) - left + 15) // 16 + 1
        height = (max(y for _, _, y in tiles) - top + 15) // 16 + 1
        looks = {sprite.attr & 0x7F for sprite, _ in group}
        # a tile over another one (a body on its own shadow) does not fit in a grid of one tile per place
        overlaid = len({(x, y) for _, x, y in tiles}) < len(tiles)
        if len(looks) == 1 and not overlaid and not any((x - left) % 16 or (y - top) % 16 for _, x, y in tiles):
            grid = [empty_code] * (width * height)
            for tile, x, y in tiles:
                grid[(y - top) // 16 * width + (x - left) // 16] = tile
            codes = tuple(grid)
        else:       # blocks off the 16-pixel grid or one over another, with linked colour groups (contact grouping) or joined by hand
            codes = tuple(tile for tile, _, _ in tiles)
            parts = tuple((x - left, y - top, ((sprite.attr & 0x1F) - (attr & 0x1F)) & 0x1F)
                          for sprite, entry_tiles in group for _, x, y in entry_tiles)
            if len({look & 0x60 for look in looks}) > 1:        # parts flipped unlike the first one
                flips = [((sprite.attr ^ attr) >> 5) & 3 for sprite, entry_tiles in group for _ in entry_tiles]
                parts = tuple((*part, flip) for part, flip in zip(parts, flips))
    return cps2.Cps2Sprite(
        x=(left + SCREEN_ORIGIN_X) & mask, y=(top + SCREEN_ORIGIN_Y) & mask, width=width, height=height,
        color_group=attr & 0x1F, flip_x=bool(attr & 0x20), flip_y=bool(attr & 0x40), priority=0,
        tile_codes=codes, parts=parts)


TOUCH_GAP = 2      # pixels between two tiles that still touch


MIRRORED_MAX = 16       # most entries of a picture made of mirrored copies
CONTACT_LOOKBACK = 2   # contact grouping: an entry may touch one of the last objects of its colour


def group_entries(entries, grouping: str = GROUPING_GRID, linked: dict[int, int] | None = None,
                  max_gap: int | None = None):
    """Join consecutive sprite list entries into objects. `entries`: (Cps1Sprite, sprite_tiles) in list order.

    "grid" (default, Final Fight): a character is a run of 16x16 entries with the same colour and flip on a common
    16-pixel grid; an entry joins the object of the entry before it when it has the same colour and flip bits, its
    tiles lie on the object's grid and touch one of its tiles.
    "contact" (Cadillacs and Dinosaurs): a character is a run of blocks of any size, 8 pixels off each other, in one
    colour group (or in groups `linked` by the profile: colour -> first colour of its set). An entry joins the last
    CONTACT_LOOKBACK objects of its colour with the same flip bits whose blocks overlap or touch it: touching two,
    it makes them one (the head and the tail of a raptor, joined by the body drawn after them). Pictures made of
    mirrored copies of a quarter or a half (explosions) come first, see mirrored_pictures: nothing else joins them.
    With `max_gap` (CPS-2) the last objects are those with less than max_gap entries of other colours since their
    last block, however many they are."""
    groups = []
    if grouping == GROUPING_CONTACT:
        linked = linked or {}
        by_color: dict[int, list] = {}
        drawn: dict[int, int] = {}      # with max_gap: colour group -> its entries so far...
        others: dict[int, int] = {}     # ...and entry -> entries of other colour groups before it
        entries = list(entries)
        pictures = mirrored_pictures(entries)
        picture_end = 0
        for place, (sprite, tiles) in enumerate(entries):
            if place < picture_end:
                continue
            if place in pictures:
                picture_end = pictures[place]
                groups.append(entries[place:picture_end])
                continue
            color = sprite.attr & 0x1F
            same = by_color.setdefault(linked.get(color, color), [])
            if max_gap is None:
                recent = same[-CONTACT_LOOKBACK:]
            else:               # entries of other colours listed since the last block of the object
                others[sprite.index] = place - drawn.get(color, 0)
                drawn[color] = drawn.get(color, 0) + 1
                recent = [group for group in same
                          if others[sprite.index] - others.get(group[-1][0].index, -max_gap) < max_gap]
            touched = [group for group in recent if _touches(group, sprite, tiles)]
            if touched:
                group = touched[0]
                for other in touched[1:]:
                    group.extend(other)
                    same[:] = [item for item in same if item is not other]
                    groups[:] = [item for item in groups if item is not other]
                group.append((sprite, tiles))
                group.sort(key=lambda entry: entry[0].index)        # list order: the first entry is on top
            else:
                group = [(sprite, tiles)]
                same.append(group)
                groups.append(group)
        return groups
    for sprite, tiles in entries:
        if groups and _joins(groups[-1], sprite, tiles):
            groups[-1].append((sprite, tiles))
        else:
            groups.append([(sprite, tiles)])
    return groups


class PoseSplitter:
    """Contact grouping: takes apart characters of one colour that overlap (two soldiers in one object), from the
    poses seen alone in the same captures. The entries of a character are consecutive in the sprite list, so an
    object is split into runs of entries when
    - every run is a pose seen alone, whole on the screen; or
    - one run is such a pose, seen alone at least SEEN_ALONE times and more often than the object itself, and the
      entries before and after it are large enough to be something else (a new pose; split again if possible).
    Without the second condition a picture seen once while it was being drawn (a title) would split the whole one."""

    MIN_TILES = 8       # a smaller piece is a weapon, a shadow, a limb: never split off
    SEEN_ALONE = 4

    def __init__(self, nonempty, width: int, height: int):
        self.nonempty = nonempty        # tile -> bool
        self.width, self.height = width, height
        self.seen: dict[tuple, int] = {}
        self.known: set[tuple] = set()
        self._cuts: dict[tuple, list[tuple[int, int]]] = {}

    def _tiles(self, group) -> list[tuple[int, int, int]]:
        return [tile for _, tiles in group for tile in tiles if self.nonempty(tile[0])]

    @staticmethod
    def _pose(group, tiles) -> tuple:
        left, top = min(x for _, x, _ in tiles), min(y for _, _, y in tiles)
        return group[0][0].attr & 0x60, tuple(sorted((tile, x - left, y - top) for tile, x, y in tiles))

    def learn(self, groups) -> None:
        """The objects of one frame, before any split."""
        for group in groups:
            tiles = self._tiles(group)
            if len(tiles) < self.MIN_TILES:
                continue
            pose = self._pose(group, tiles)
            self.seen[pose] = self.seen.get(pose, 0) + 1
            if (min(x for _, x, _ in tiles) >= 0 and max(x for _, x, _ in tiles) + 16 <= self.width
                    and min(y for _, _, y in tiles) >= 0 and max(y for _, _, y in tiles) + 16 <= self.height):
                self.known.add(pose)

    def split(self, groups) -> list:
        return [group[start:end] for group in groups for start, end in self._runs(group)]

    def _runs(self, group) -> list[tuple[int, int]]:
        whole = [(0, len(group))]
        tiles = [self._tiles([entry]) for entry in group]
        if len(group) < 2 or sum(map(len, tiles)) < 2 * self.MIN_TILES:
            return whole
        x0, y0 = group[0][1][0][1:]
        shape = (group[0][0].attr & 0x60, tuple(tuple((tile, x - x0, y - y0) for tile, x, y in entry)
                                                for entry in tiles))
        if shape not in self._cuts:
            self._cuts[shape] = self._cut(group, tiles) or whole
        return self._cuts[shape]

    def _cut(self, group, tiles) -> list[tuple[int, int]] | None:
        count = len(group)
        runs = {}                       # (start, end) -> (tiles, pose) of the runs that are known poses
        for start in range(count):
            run = []
            for end in range(start + 1, count + 1):
                run = run + tiles[end - 1]
                if len(run) >= self.MIN_TILES and (start, end) != (0, count):
                    pose = self._pose(group, run)
                    if pose in self.known:
                        runs[start, end] = len(run), pose
        if not runs:
            return None
        best: dict[int, list] = {0: []}     # entries covered by known poses -> the fewest runs
        for start, end in sorted(runs, key=lambda run: (run[1], run[0])):
            if start in best and (end not in best or len(best[start]) + 1 < len(best[end])):
                best[end] = best[start] + [(start, end)]
        if count in best:
            return best[count]
        here = self.seen.get(self._pose(group, [tile for entry in tiles for tile in entry]), 0)
        for start, end in sorted(runs, key=lambda run: -runs[run][0]):
            alone = self.seen[runs[start, end][1]]
            rest = [(a, b) for a, b in ((0, start), (end, count)) if a < b]
            if alone >= self.SEEN_ALONE and alone > here and all(
                    sum(map(len, tiles[a:b])) >= self.MIN_TILES for a, b in rest):
                pieces = [(start, end)]
                for a, b in rest:
                    pieces += [(a + c, a + d) for c, d in self._runs(group[a:b])]
                return sorted(pieces)
        return None


def placed_tiles(sprite: cps2.Cps2Sprite, codes, nonempty) -> list[tuple[int, int, int]]:
    """(tile, x, y) in pixels of the non-empty tiles of an object."""
    places = [part[:2] for part in sprite.parts] or [(n % sprite.width * 16, n // sprite.width * 16)
                                                     for n in range(len(codes))]
    return [(code, x, y) for code, (x, y) in zip(codes, places) if nonempty[code]]


def whole_on_screen(sprite: cps2.Cps2Sprite, placed, width: int, height: int) -> bool:
    """Every tile of the object inside the screen: the games do not list the blocks beyond its edges."""
    x, y = sprite.x - SCREEN_ORIGIN_X, sprite.y - SCREEN_ORIGIN_Y
    return (x + min(place[1] for place in placed) >= 0 and x + max(place[1] for place in placed) + 16 <= width
            and y + min(place[2] for place in placed) >= 0 and y + max(place[2] for place in placed) + 16 <= height)


def cut_patterns(placed: dict, whole: set) -> set:
    """The patterns to leave out: never seen whole on the screen and part of a larger pattern (a character cut by
    the edge of the screen, seen complete elsewhere). `placed`: pattern -> placed_tiles; a pattern is (width,
    height, codes, flip x, flip y, parts)."""
    tiles = {pattern: set(places) for pattern, places in placed.items()}
    where: dict[tuple, list] = {}
    for pattern, places in tiles.items():
        for code, x, y in places:
            where.setdefault((code, pattern[3], pattern[4]), []).append((pattern, x, y))
    cut = set()
    for pattern, places in tiles.items():
        if pattern in whole or not places:
            continue
        flips = pattern[3], pattern[4]
        code, x0, y0 = min(places, key=lambda place: (len(where[(place[0], *flips)]), place))
        for other, x, y in where[(code, *flips)]:
            if len(tiles[other]) > len(places) and all(
                    (tile, tx + x - x0, ty + y - y0) in tiles[other] for tile, tx, ty in places):
                cut.add(pattern)
                break
    return cut


def _tiles_box(tiles) -> tuple[int, int, int, int]:
    return (min(x for _, x, _ in tiles), min(y for _, _, y in tiles),
            max(x for _, x, _ in tiles) + 16, max(y for _, _, y in tiles) + 16)


def mirrored_pictures(entries) -> dict[int, int]:
    """Pictures drawn with mirrored copies of their quarters or halves, as the explosions of Cadillacs and Dinosaurs:
    entries that follow one another in the sprite list, {place of the first: place after the last}."""
    pictures, start = {}, 0
    while start < len(entries):
        end = start + 1
        while (end < len(entries) and end - start < MIRRORED_MAX
               and entries[end][0].index == entries[end - 1][0].index + 1
               and (entries[end][0].attr ^ entries[start][0].attr) & 0x1F == 0):
            end += 1
            if _is_mirrored(entries[start:end]):        # the shortest: another explosion may follow in the list
                pictures[start] = end
                break
        start = pictures.get(start, start + 1)
    return pictures


def _is_mirrored(entries) -> bool:
    """A connected outline equal to its mirror images, with the first and the last block drawn both upright and upside
    down (so that a cloud of smoke before an explosion is not taken for a part of it). Characters do not pass: they
    are never upside down."""
    flips: dict[int, set] = {}
    for entry, _ in entries:
        flips.setdefault(entry.code, set()).add(entry.attr & 0x40)
    if len(flips[entries[0][0].code]) < 2 or len(flips[entries[-1][0].code]) < 2:
        return False
    cells = {(x, y) for _, tiles in entries for _, x, y in tiles}
    across = min(x for x, _ in cells) + max(x for x, _ in cells)
    down = min(y for _, y in cells) + max(y for _, y in cells)
    if any((across - x, y) not in cells or (x, down - y) not in cells for x, y in cells):
        return False
    reached = [next(iter(cells))]
    missing = cells - set(reached)
    while reached and missing:
        x, y = reached.pop()
        near = {cell for cell in missing if abs(cell[0] - x) <= 16 and abs(cell[1] - y) <= 16}
        missing -= near
        reached.extend(near)
    return not missing


def _touches(group, sprite, tiles) -> bool:
    if (sprite.attr & 0x60) != (group[0][0].attr & 0x60):     # flips
        return False
    x0, y0, x1, y1 = _tiles_box(tiles)
    for _, entry_tiles in group:
        a0, b0, a1, b1 = _tiles_box(entry_tiles)
        if x0 <= a1 + TOUCH_GAP and a0 <= x1 + TOUCH_GAP and y0 <= b1 + TOUCH_GAP and b0 <= y1 + TOUCH_GAP:
            return True
    return False


def _graphics_options(setname: str, parent: str | None) -> dict:
    """graphics_options of the game's profile (local, then community; the parent's for a clone without its own)."""
    from ..game_data import load_game_profiles

    try:
        profiles = load_game_profiles()
    except (OSError, ValueError):
        profiles = {}
    profile = profiles.get(setname) or (profiles.get(parent) if parent else None) or {}
    return profile.get("graphics_options") or {}


def profile_grouping(setname: str, parent: str | None = None, choices: tuple = GROUPINGS,
                     default: str = GROUPING_GRID) -> str:
    """The object grouping of a game: graphics_options.object_grouping of its profile or `default`."""
    from ..i18n import tr

    value = _graphics_options(setname, parent).get("object_grouping") or default
    if value not in choices:
        raise ValueError(tr("Unknown object grouping {value!r} in the profile of {setname}: use {choices}").format(
            value=value, setname=setname, choices=", ".join(choices)))
    return value


def profile_linked_colors(setname: str, parent: str | None = None) -> dict[int, int]:
    """graphics_options.linked_colors of the game's profile ([[30, 31], ...]: colour groups of one character drawn
    with two palettes) as colour group -> first group of its set."""
    sets = _graphics_options(setname, parent).get("linked_colors") or []
    return {int(color): int(colors[0]) for colors in sets for color in colors}


def _joins(group, sprite, tiles) -> bool:
    first = group[0][0]
    if (sprite.attr & 0x7F) != (first.attr & 0x7F):        # colour group and flips
        return False
    origin_x, origin_y = group[0][1][0][1], group[0][1][0][2]
    if any((x - origin_x) % 16 or (y - origin_y) % 16 for _, x, y in tiles):
        return False
    placed = {(x, y) for _, entry_tiles in group for _, x, y in entry_tiles}
    if any((x, y) in placed for _, x, y in tiles):   # a second copy, not a new part
        return False
    return any(abs(x - px) <= 16 + TOUCH_GAP and abs(y - py) <= 16 + TOUCH_GAP and (abs(x - px) <= 16 or
               abs(y - py) <= 16) for _, x, y in tiles for px, py in placed)


def board_for_session(session) -> Cps1Board:
    manifest = session.manifest
    return Cps1Board(game_config(manifest["setname"], manifest.get("parent")),
                     profile_grouping(manifest["setname"], manifest.get("parent")),
                     profile_linked_colors(manifest["setname"], manifest.get("parent")))
