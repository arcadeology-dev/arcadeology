"""Fonts of the text layer: the 8x8 characters a game draws in its text layer (Neo Geo fix layer, CPS-2 scroll1),
in the colours seen on screen, a guess of which code is which letter, and a bitmap font ready to use elsewhere.

The letters are found by shape: every run of 26 consecutive codes is compared with the letters A-Z of a few
reference typefaces, and the run that looks most like the alphabet wins. One code alone may look like several
letters; 26 in a row in the right order do not happen by chance. Digits are searched the same way; when they sit
where ASCII puts them (17 codes before the A) the whole ASCII table is taken from the same place.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .layout import HIGHLIGHT, Cell, Panel, Sheet, render_sheet, tile_image

GLYPH = 8
BLOCK = 256
FEATURE = 12                    # side of the square every shape is reduced to before comparing
NARROW = 0.4                    # narrower than this (I, 1, a dash) a shape keeps its proportions
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LOWERCASE = LETTERS.lower()
DIGITS = "0123456789"
FIRST_ASCII, LAST_ASCII = 0x20, 0x7F
# tiles across and down of one character: the tiles below are one row of 16 codes further
LAYOUTS = {"8x8": (1, 1), "8x16": (1, 2), "16x16": (2, 2)}
# a run is a font when it looks like the alphabet on average and the game drew some of it
MIN_SCORE = 0.65
CONFIRM_SCORE = 0.5             # digits or lowercase exactly where ASCII puts them need less to be believed
MIN_SEEN = 3
MAX_FONTS = 4
REFERENCE_FONTS = ("consolab.ttf", "courbd.ttf", "lucon.ttf", "arialbd.ttf", "verdanab.ttf", "tahomabd.ttf")
SAMPLE_LINES = ("ARCADEOLOGY 0123456789", "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG",
                "the quick brown fox jumps over the lazy dog")
BACKDROP = (20, 20, 42, 255)
LAYER_NAMES = {"neogeo": "fix layer", "cps1": "scroll1", "cps2": "scroll1"}
REPORT = "fonts_report.json"


@dataclass
class GlyphSet:
    """All the characters of one graphics source, by code: (codes, 8, 8) pens."""

    name: str
    pixels: np.ndarray
    transparent: int
    nonempty: np.ndarray = field(init=False)

    def __post_init__(self):
        self.nonempty = np.any(self.pixels != self.transparent, axis=(1, 2))


@dataclass
class FontUsage:
    family: str
    sets: list[GlyphSet]
    counts: dict[str, Counter]                  # set name -> (code, colour key) -> frames
    colours: dict[bytes, np.ndarray]            # colour key -> (16,) ARGB uint32
    samples: int = 0
    rotation: int = 0                           # degrees the screen is turned (vertical games)

    def glyph(self, glyph_set: GlyphSet, code: int) -> np.ndarray:
        return np.rot90(glyph_set.pixels[code], -(self.rotation // 90))


@dataclass
class Font:
    glyph_set: str
    letters: int                                # code of the top left tile of the A
    score: float
    seen: int                                   # letters the game drew
    digits: int | None = None
    digit_score: float = 0.0
    ascii: bool = False
    lowercase: int | None = None
    characters: dict[str, int] = field(default_factory=dict)
    layout: str = "8x8"
    first: int = 0                              # column of the A in its row of the table
    digit_first: int = 0
    lowercase_first: int = 0

    @property
    def width(self) -> int:
        return GLYPH * LAYOUTS[self.layout][0]

    @property
    def height(self) -> int:
        return GLYPH * LAYOUTS[self.layout][1]


# ----------------------------------------------------------------------------------------------- collection
def _argb(rgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(rgb, np.uint32)
    return (0xFF000000 | (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]).astype(np.uint32)


def neogeo_usage(sessions, sample_every: int = 1, progress=None) -> FontUsage:
    """Characters of the fix layer in every saved VRAM frame: the cartridge S ROM or, while the BIOS draws, its sfix."""
    from .boards import snk_neogeo as ng

    region = sessions[0].region
    sets = [GlyphSet("fix", ng.decode_fix_tiles(region(ng.FIXED_REGION)), 0),
            GlyphSet("bios", ng.decode_fix_tiles(region(ng.FIXED_BIOS_REGION)), 0)]
    usage = FontUsage("neogeo", sets, {glyph_set.name: Counter() for glyph_set in sets}, {})
    cache: dict[bytes, bytes] = {}
    first_row, last_row = ng.FIRST_LINE // GLYPH, ng.LAST_LINE // GLYPH
    for session in sessions:
        frames = ng.NeoGeoSessionFrames(session)
        indexes = list(frames.vram.frame_indexes()) if hasattr(frames.vram, "frame_indexes") \
            else list(range(len(frames.vram)))
        for index in indexes[::max(1, sample_every)]:
            if progress:
                progress()
            if not frames.has(index):
                continue
            vram = np.asarray(frames.vram[index]).view("<u2")
            words = vram[ng.FIX_MAP:ng.FIX_MAP + 40 * 32].reshape(40, 32)[:, first_row:last_row + 1]
            glyph_set = sets[0] if int(frames.values[ng.ITEM_FIXED_LAYER_SOURCE][index]) else sets[1]
            palette = frames.active_palette(index)
            shadow = bool(int(frames.values[ng.ITEM_SCREEN_SHADOW][index]))
            usage.samples += 1
            for word in np.unique(words).tolist():
                code = (word & 0x0FFF) % len(glyph_set.pixels)
                if not glyph_set.nonempty[code]:
                    continue
                colour = word >> 12
                raw = palette[colour * 16:colour * 16 + 16].tobytes() + bytes([shadow])
                key = cache.get(raw)
                if key is None:
                    argb = _argb(ng.palette_rgb(palette[colour * 16:colour * 16 + 16], shadow))
                    key = cache[raw] = argb.tobytes()
                    usage.colours[key] = argb
                usage.counts[glyph_set.name][(code, key)] += 1
    return usage


def cps2_usage(sessions, palettes: np.ndarray, palette_maps, progress=None, board=None) -> FontUsage:
    """Characters of scroll1 in the GFX RAM samples. A scroll1 code is a 16x8 ROM tile: even map columns show its
    left half and odd columns its right half, so the two halves are two sets of characters. `board`: a CPS-1 board
    (capcom_cps1.Cps1Board), whose codes are ROM tiles after the game's bank mapper; default CPS-2."""
    from . import cps2_tilemaps, gfx
    from .boards import capcom_cps2

    board = board or capcom_cps2
    family = getattr(board, "family", "cps2")
    graphics = sessions[0].region(board.GFX_REGION)
    offset = board.TILEMAP_CODE_OFFSET[1]
    tiles = board.Cps2TileGraphics(gfx.decode(graphics, board.SCROLL1_LAYOUT),
                                   gfx.decode(graphics, board.SCROLL1_RIGHT_LAYOUT), np.zeros((0, 1, 1), np.uint8),
                                   np.zeros((0, 1, 1), np.uint8))
    end = offset + 0x10000 if family == "cps2" else len(tiles.scroll1)     # CPS-1: the whole ROM, after the mapper
    sets = [GlyphSet("left", tiles.scroll1[offset:end], board.TRANSPARENT),
            GlyphSet("right", tiles.scroll1_right[offset:end], board.TRANSPARENT)]
    from . import orientation

    usage = FontUsage(family, sets, {glyph_set.name: Counter() for glyph_set in sets}, {},
                      rotation=orientation.rotation_of(sessions[0].manifest))
    found = cps2_tilemaps.collect_tilemap_usage(sessions, palette_maps, tiles, board=board, layers=(1,))
    usage.samples = found.samples
    base = board.TILEMAP_COLOR_BASE[1]
    for (element, group, palette_id), samples in found.counts[1].items():
        code, half = divmod(element, 2)
        argb = np.asarray(palettes[palette_id][(base + group) * board.COLOR_GRANULARITY:
                                               (base + group + 1) * board.COLOR_GRANULARITY], np.uint32)
        argb = argb | np.uint32(0xFF000000)
        key = argb.tobytes()
        usage.colours[key] = argb
        usage.counts[sets[half].name][(code, key)] += samples
    return usage


# ------------------------------------------------------------------------------------------------ the letters
def shape(mask: np.ndarray) -> np.ndarray | None:
    """A drawn shape reduced to FEATURE x FEATURE, mean removed, unit length. The shape is cropped and stretched to
    fill the square, so that a squat 8x8 letter and a tall letter of a typeface compare; a narrow one (I, 1) keeps
    its proportions, centred, or it would become a block."""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return None
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    height, width = crop.shape
    if width < NARROW * height or height < NARROW * width:
        side = max(height, width)
        square = np.zeros((side, side), np.uint8)
        top, left = (side - height) // 2, (side - width) // 2
        square[top:top + height, left:left + width] = crop
        crop = square
    vector = np.asarray(Image.fromarray(crop).resize((FEATURE, FEATURE), Image.BILINEAR), float).ravel()
    vector -= vector.mean()
    norm = np.linalg.norm(vector)
    return vector / norm if norm else None


_REFERENCES: dict[str, np.ndarray] | None = None


def reference_shapes() -> dict[str, np.ndarray]:
    """Per character, the shapes of the reference typefaces found on this computer: (fonts, FEATURE**2)."""
    global _REFERENCES
    if _REFERENCES is None:
        faces = []
        for name in REFERENCE_FONTS:
            try:
                faces.append(ImageFont.truetype(name, 40))
            except OSError:
                pass
        if not faces:
            faces = [ImageFont.load_default(size=40)]
        _REFERENCES = {}
        for char in LETTERS + LOWERCASE + DIGITS:
            vectors = []
            for face in faces:
                picture = Image.new("L", (64, 64), 0)
                ImageDraw.Draw(picture).text((8, 4), char, fill=255, font=face)
                vector = shape(np.asarray(picture) > 127)
                if vector is not None:
                    vectors.append(vector)
            for drawing in PIXEL_REFERENCES.get(char, ()):
                vector = shape(np.array([[c == "#" for c in row] for row in drawing]))
                if vector is not None:
                    vectors.append(vector)
            _REFERENCES[char] = np.stack(vectors)
    return _REFERENCES


# shapes common in pixel fonts that no typeface of the computer has: the A with a flat top
PIXEL_REFERENCES = {
    "A": ((".####.",
           "#....#",
           "#....#",
           "######",
           "#....#",
           "#....#"),),
}


def background_pen(pens: np.ndarray, transparent: int) -> int | None:
    """The pen of the box some fonts draw behind every character (white letters on black boxes), or None."""
    if (pens != transparent).mean() < 0.75:
        return None
    border = np.concatenate([pens[0], pens[-1], pens[:, 0], pens[:, -1]])
    background = Counter(border.tolist()).most_common(1)[0][0]
    return background if (pens == background).mean() >= 0.45 else None     # else: a big character with a shadow


def ink(pens: np.ndarray, transparent: int) -> np.ndarray:
    """The pixels that draw the character: every pixel but the transparent ones, the box behind it, its outline and
    its shadow."""
    background = background_pen(pens, transparent)
    if background is None:
        return without_shadow(pens, without_outline(pens, pens != transparent))
    return without_shadow(pens, (pens != background) & (pens != transparent))


def without_outline(pens: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """`mask` without an outline: a pen that draws nearly all the edge of the character (the pixels next to the
    outside) while other pens fill it, as in letters with a dark border."""
    total = int(mask.sum())
    if len(np.unique(pens[mask])) < 2:
        return mask
    inside = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), bool)
    inside[1:-1, 1:-1] = mask
    edge = mask & ~(inside[:-2, 1:-1] & inside[2:, 1:-1] & inside[1:-1, :-2] & inside[1:-1, 2:])
    pen, count = Counter(pens[edge].tolist()).most_common(1)[0]
    own = int((mask & (pens == pen)).sum())
    if count < 0.9 * int(edge.sum()) or own > 0.8 * total or total - own < 4:
        return mask
    return mask & (pens != pen)


def without_shadow(pens: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """`mask` without a drop shadow: a pen whose pixels nearly all have a pixel of another pen of the mask to their
    left, above or above-left (the character drawn again one pixel lower and to the right, in a dark pen)."""
    shadow, best = None, 0
    total = int(mask.sum())
    for pen in np.unique(pens[mask]).tolist():
        own = mask & (pens == pen)
        count = int(own.sum())
        if count == total or count > 0.6 * total or count <= best:
            continue
        behind = mask & ~own            # grows through the shadow: a shadow two pixels thick is still behind
        for _ in range(GLYPH):
            near = np.zeros_like(behind)
            near[:, 1:] |= behind[:, :-1]
            near[1:, :] |= behind[:-1, :]
            near[1:, 1:] |= behind[:-1, :-1]
            grown = behind | (own & near)
            if (grown == behind).all():
                break
            behind = grown
        if (own & behind).sum() >= 0.9 * count:
            shadow, best = pen, count
    return mask if shadow is None else mask & (pens != shadow)


def per_row(layout: str) -> int:
    return 16 // LAYOUTS[layout][0]


def place(layout: str, index: int) -> int:
    """Code of the index-th character of a table from the code of its first one: tables are rows of 16 codes, a
    character `width` codes across and `height` rows of 16 down (16x16 fonts: 8 characters a row, every other row)."""
    width, height = LAYOUTS[layout]
    return index % per_row(layout) * width + index // per_row(layout) * 16 * height


def tile_codes(layout: str, code: int) -> list[int]:
    width, height = LAYOUTS[layout]
    return [code + 16 * row + column for row in range(height) for column in range(width)]


def stacked(usage: FontUsage, glyph_set: GlyphSet, code: int, layout: str) -> np.ndarray | None:
    """The pens of the character whose top left tile is `code`."""
    width, height = LAYOUTS[layout]
    if code < 0 or code + 16 * (height - 1) + width - 1 >= len(glyph_set.pixels):
        return None
    return np.vstack([np.hstack([usage.glyph(glyph_set, code + 16 * row + column) for column in range(width)])
                      for row in range(height)])


def _spread(flags: np.ndarray, layout: str) -> np.ndarray:
    """flags[code] or the flag of any other tile of the character whose top left tile is code."""
    out = flags.copy()
    for shift in tile_codes(layout, 0)[1:]:
        out[:-shift] |= flags[shift:]
    return out


def _features(usage: FontUsage, glyph_set: GlyphSet, layout: str, near: np.ndarray | None = None) -> np.ndarray:
    """Shape of the character whose top left tile is at every code; with `near`, only at those codes."""
    features = np.zeros((len(glyph_set.pixels), FEATURE * FEATURE))
    drawn = _spread(glyph_set.nonempty, layout)
    if near is not None:
        drawn &= near
    for code in np.flatnonzero(drawn):
        pens = stacked(usage, glyph_set, int(code), layout)
        if pens is None:
            continue
        vector = shape(ink(pens, glyph_set.transparent))
        if vector is not None:
            features[code] = vector
    return features


class Likeness:
    """How much the character at every code looks like each reference character: one comparison per code and
    character, then the runs of every table are sums of shifted rows."""

    def __init__(self, features: np.ndarray):
        self.size = len(features)
        self.rows = np.flatnonzero(features.any(axis=1))
        self.features = features[self.rows]
        self.cache: dict[str, np.ndarray] = {}

    def __call__(self, char: str) -> np.ndarray:
        found = self.cache.get(char)
        if found is None:
            found = np.zeros(self.size)
            if len(self.rows):
                found[self.rows] = np.clip((self.features @ reference_shapes()[char].T).max(axis=1), 0, None)
            self.cache[char] = found
        return found


def run_scores(likeness: Likeness, chars: str, layout: str = "8x8", first: int = 0, seen: np.ndarray | None = None):
    """score[c] = how much the characters of a table look like `chars` when chars[0] is its first-th character and its
    top left tile is at code c (mean of the best reference match); `drawn[c]`: how many of them the game drew."""
    places = [place(layout, first + number) - place(layout, first) for number in range(len(chars))]
    count = likeness.size - max(places) - tile_codes(layout, 0)[-1]
    if count <= 0:
        return np.zeros(0), np.zeros(0, int)
    scores = np.zeros(count)
    drawn = np.zeros(count, int)
    for shift, char in zip(places, chars):
        scores += likeness(char)[shift:shift + count]
        if seen is not None:
            drawn += seen[shift:shift + count]
    scores /= len(chars)
    if layout != "8x8":         # a table of characters of several tiles starts at the start of a row of 16 codes
        start = np.arange(count) - place(layout, first)
        scores[start % 16 != 0] = 0
    return scores, drawn


def score_at(features: Likeness, chars: str, layout: str, first: int, code: int) -> float:
    scores, _ = run_scores(features, chars, layout, first)
    return float(scores[code]) if 0 <= code < len(scores) else 0.0


def _seen(usage: FontUsage, glyph_set: GlyphSet, layout: str) -> np.ndarray:
    seen = np.zeros(len(glyph_set.pixels), bool)
    for code, _ in usage.counts[glyph_set.name]:
        seen[code] = True
    return _spread(seen, layout)


def phases(layout: str) -> range:
    """Where the first character may sit in the first row of a table (all the same for 8x8 characters)."""
    return range(1) if layout == "8x8" else range(per_row(layout))


def overlaps(taken: np.ndarray, layout: str, first: int, chars: int, count: int) -> np.ndarray:
    """For every code of the first character, whether a tile of the table already belongs to a font."""
    blocked = np.zeros(count, bool)
    if not taken.any():
        return blocked
    for number in range(chars):
        for tile in tile_codes(layout, place(layout, first + number) - place(layout, first)):
            part = taken[tile:tile + count]
            blocked[:len(part)] |= part
    return blocked


def find_fonts(usage: FontUsage) -> list[Font]:
    """The alphabets of every set, best first; a set may hold several (a small and a large font)."""
    fonts = []
    for glyph_set in usage.sets:
        if not usage.counts[glyph_set.name]:
            continue
        taken = np.zeros(len(glyph_set.pixels), bool)
        near = near_seen(usage, glyph_set)
        candidates = []
        for layout in LAYOUTS:
            features = Likeness(_features(usage, glyph_set, layout, near))
            seen = _seen(usage, glyph_set, layout)
            for first in phases(layout):
                scores, drawn = run_scores(features, LETTERS, layout, first, seen)
                candidates.append((layout, first, features, seen, scores, drawn))
        for _ in range(MAX_FONTS):
            best = None
            for layout, first, features, seen, scores, drawn in candidates:
                if not scores.size:
                    continue
                free = ~overlaps(taken, layout, first, len(LETTERS), len(scores))
                usable = np.where((drawn >= MIN_SEEN) & free, scores, 0)
                if best is None or usable.max() > best[0]:
                    code = int(usable.argmax())
                    best = (float(usable[code]), layout, first, code, int(drawn[code]), features, seen)
            if best is None or best[0] < MIN_SCORE:
                break
            score, layout, first, code, drawn_letters, features, seen = best
            font = Font(glyph_set.name, code, score, drawn_letters, layout=layout, first=first)
            _add_digits(font, features, seen, taken)
            _add_lowercase(font, features)
            font.characters = font_characters(font, glyph_set)
            _repair_letters(font, features, taken)
            for top in font.characters.values():
                for tile in tile_codes(layout, top):
                    if tile < len(taken):
                        taken[tile] = True
            fonts.append(font)
    fonts.sort(key=lambda font: (font.glyph_set == "bios", -font.seen, -font.score))   # the game's own fonts first
    return drop_copies(usage, fonts)


def ascii_origin(font: Font) -> int | None:
    """Code of ASCII 0 if the A sits where an ASCII table puts it (column 65 of the table), else None."""
    if font.layout != "8x8" and font.first != ord("A") % per_row(font.layout):
        return None
    return font.letters - place(font.layout, ord("A"))


def _add_digits(font: Font, features: Likeness, seen: np.ndarray, taken: np.ndarray) -> None:
    origin = ascii_origin(font)
    if origin is not None:
        code = origin + place(font.layout, ord("0"))
        score = score_at(features, DIGITS, font.layout, ord("0") % per_row(font.layout), code)
        if score >= CONFIRM_SCORE:
            font.digits, font.digit_score, font.ascii = code, score, True
            return
    best = (0.0, None, 0)
    for first in phases(font.layout):
        scores, drawn = run_scores(features, DIGITS, font.layout, first, seen)
        if not scores.size:
            continue
        # close to the letters (a capture may show no number in that font; far away they belong to another font)
        close = np.abs(np.arange(len(scores)) - font.letters) < 2 * BLOCK
        scores = np.where(~overlaps(taken, font.layout, first, len(DIGITS), len(scores)) & close, scores, 0)
        code = int(scores.argmax())
        if scores[code] > best[0]:
            best = (float(scores[code]), code, first)
    if best[0] >= MIN_SCORE:
        font.digit_score, font.digits, font.digit_first = best


def _add_lowercase(font: Font, features: Likeness) -> None:
    origin = ascii_origin(font)
    if font.ascii:
        code = origin + place(font.layout, ord("a"))
        if score_at(features, LOWERCASE, font.layout, ord("a") % per_row(font.layout), code) >= CONFIRM_SCORE:
            font.lowercase = code
        return
    # a table in its own order: the lowercase letters often follow the Z
    first = (font.first + len(LETTERS)) % per_row(font.layout)
    code = font.letters + place(font.layout, font.first + len(LETTERS)) - place(font.layout, font.first)
    if score_at(features, LOWERCASE, font.layout, first, code) >= CONFIRM_SCORE:
        font.lowercase, font.lowercase_first = code, first


def font_characters(font: Font, glyph_set: GlyphSet) -> dict[str, int]:
    """Character -> code of its top left tile. ASCII fonts take every printable character from the same table (empty
    codes left out, except the space); other fonts only the letters and digits found."""
    def drawn(code: int) -> bool:
        tiles = tile_codes(font.layout, code)
        return 0 <= code and tiles[-1] < len(glyph_set.pixels) and any(glyph_set.nonempty[tile] for tile in tiles)

    def run(chars: str, code: int, first: int) -> dict[str, int]:
        return {char: code + place(font.layout, first + number) - place(font.layout, first)
                for number, char in enumerate(chars)}

    characters = {}
    if font.ascii:
        origin = ascii_origin(font)
        for value in range(FIRST_ASCII, LAST_ASCII):
            code = origin + place(font.layout, value)
            if chr(value).islower() and font.lowercase is None:
                continue
            if drawn(code) or (value == FIRST_ASCII and code >= 0):
                characters[chr(value)] = code
        return characters
    characters.update(run(LETTERS, font.letters, font.first))
    if font.lowercase is not None:
        characters.update(run(LOWERCASE, font.lowercase, font.lowercase_first))
    if font.digits is not None:
        characters.update(run(DIGITS, font.digits, font.digit_first))
    return {char: code for char, code in characters.items() if drawn(code)}


REPAIR_DISTANCE = 8              # how far from its place a letter of a table with a gap is looked for


def _repair_letters(font: Font, features: Likeness, taken: np.ndarray) -> None:
    """Letters that look nothing like themselves at their place, when a few codes away there is one that does: a
    table with a gap (A and B before some other characters, then C to Z). A letter with no such match stays where it
    is: it may be drawn in an odd style. Not for ASCII fonts, where the place of every character is known."""
    if font.ascii or font.layout != "8x8":
        return
    used = set(font.characters.values())
    for char in LETTERS + LOWERCASE + DIGITS:
        code = font.characters.get(char)
        likeness = features(char)
        if code is None or likeness[code] >= CONFIRM_SCORE:
            continue
        near = [other for other in range(max(0, code - REPAIR_DISTANCE), min(len(likeness), code + REPAIR_DISTANCE + 1))
                if other not in used and not taken[other] and likeness[other] >= MIN_SCORE]
        if near:
            font.characters[char] = max(near, key=lambda other: likeness[other])
            used = set(font.characters.values())


def near_seen(usage: FontUsage, glyph_set: GlyphSet) -> np.ndarray:
    """The codes of the blocks of 256 holding a character seen on screen, and of the blocks around them: a font the game
    uses has some letters on screen, and its whole table lies within two blocks of them."""
    blocks = np.zeros(len(glyph_set.pixels) // BLOCK + 2, bool)
    for code, _ in usage.counts[glyph_set.name]:
        blocks[code // BLOCK] = True
    around = blocks.copy()
    around[1:] |= blocks[:-1]
    around[:-1] |= blocks[1:]
    return np.repeat(around, BLOCK)[:len(glyph_set.pixels)]


def drop_copies(usage: FontUsage, fonts: list[Font]) -> list[Font]:
    """One font of each: the two halves of the CPS-2 scroll1 tiles often hold the same font twice."""
    kept, pictures = [], []
    for font in fonts:
        glyph_set = next(item for item in usage.sets if item.name == font.glyph_set)
        picture = b"".join(stacked(usage, glyph_set, font.characters[char], font.layout).tobytes()
                           for char in LETTERS if char in font.characters)
        if picture not in pictures:
            kept.append(font)
            pictures.append(picture)
    return kept


# ---------------------------------------------------------------------------------------------------- output
def code_colours(usage: FontUsage, name: str) -> dict[int, bytes]:
    """The colour each code was seen in most often."""
    best: dict[int, tuple[int, bytes]] = {}
    for (code, key), count in usage.counts[name].items():
        if count > best.get(code, (0, b""))[0]:
            best[code] = (count, key)
    return {code: key for code, (_, key) in best.items()}


def font_colour(usage: FontUsage, font: Font) -> bytes:
    """The colour the game drew the letters and digits of this font in most often, among the colours in which they can
    be read (the ink of another colour than a box behind it: a BIOS screen may show them all in one colour)."""
    codes = {tile for code in font.characters.values() for tile in tile_codes(font.layout, code)}
    counts = Counter()
    for (code, key), count in usage.counts[font.glyph_set].items():
        if code in codes:
            counts[key] += count
    if not counts:
        counts.update({key: count for (_, key), count in usage.counts[font.glyph_set].items()})
    glyph_set = next(item for item in usage.sets if item.name == font.glyph_set)
    letters = [stacked(usage, glyph_set, font.characters[char], font.layout)
               for char in LETTERS if char in font.characters]
    for key, _ in counts.most_common():
        if all(legible(pens, usage.colours[key], glyph_set.transparent) for pens in letters[:6]):
            return key
    return counts.most_common(1)[0][0]


def legible(pens: np.ndarray, colours: np.ndarray, transparent: int) -> bool:
    """True if the ink of a character shows: on a transparent background, or of another colour than its box."""
    shape_mask = ink(pens, transparent)
    box = (pens != transparent) & ~shape_mask
    if not box.any():
        return True
    rgb = colours & 0xFFFFFF
    return bool(set(rgb[pens[shape_mask]].tolist()) - set(rgb[pens[box]].tolist()))


def glyph_image(usage: FontUsage, glyph_set: GlyphSet, code: int, colour: bytes) -> np.ndarray:
    return tile_image(usage.glyph(glyph_set, code), usage.colours[colour], glyph_set.transparent)


def text_layer_sheet(usage: FontUsage, title: str, scale: int) -> Sheet | None:
    """One panel per set: the 256-code blocks with a character seen on screen. Each code in the colour seen most
    often; codes never seen in the colour seen most in their block, with a RED frame."""
    panels = []
    for glyph_set in usage.sets:
        colours = code_colours(usage, glyph_set.name)
        if not colours:
            continue
        block_counts: dict[int, Counter] = defaultdict(Counter)
        for (code, key), count in usage.counts[glyph_set.name].items():
            block_counts[code // 256][key] += count
        cells, labels = [], []
        for block in sorted(block_counts):
            dominant = block_counts[block].most_common(1)[0][0]
            for code in range(block * 256, min(block * 256 + 256, len(glyph_set.pixels))):
                if code % 16 == 0:
                    labels.append(f"{code:04X}")
                if not glyph_set.nonempty[code]:
                    cells.append(Cell(None))
                elif code in colours:
                    cells.append(Cell(glyph_image(usage, glyph_set, code, colours[code])))
                else:
                    cells.append(Cell(glyph_image(usage, glyph_set, code, dominant), border=HIGHLIGHT))
        cells.extend(Cell(None) for _ in range(-len(cells) % 16))
        name = {"fix": "cartridge", "bios": "BIOS", "left": "left halves", "right": "right halves"}[glyph_set.name]
        panels.append(Panel(cells, 16, GLYPH, GLYPH, title=f"{title} - {name}", row_labels=labels))
    if not panels:
        return None
    legend = [f"{title} - characters of the text layer ({LAYER_NAMES[usage.family]}), in the colour seen most often",
              "RED frame = never seen on screen: shown in the colour of its block, not verified"]
    return Sheet(panels, legend=legend, scale=scale)


def font_atlas(usage: FontUsage, font: Font, colour: bytes) -> tuple[np.ndarray, dict[str, tuple[int, int]]]:
    """ASCII 0x20-0x7F in a 16 x 6 grid of character cells, transparent background, and the place of every character."""
    glyph_set = next(item for item in usage.sets if item.name == font.glyph_set)
    width, height = font.width, font.height
    atlas = np.zeros((6 * height, 16 * width), np.uint32)
    places = {}
    # the box behind the letters, by majority: in a dense letter (N, M) the ink may be the commonest pen of the border
    boxes = Counter(background_pen(stacked(usage, glyph_set, code, font.layout), glyph_set.transparent)
                    for code in font.characters.values())
    boxes.pop(None, None)
    box = boxes.most_common(1)[0][0] if boxes else None
    for char, code in font.characters.items():
        place = ord(char) - FIRST_ASCII
        x, y = place % 16 * width, place // 16 * height
        pens = stacked(usage, glyph_set, code, font.layout)
        picture = tile_image(pens, usage.colours[colour], glyph_set.transparent)
        if box is not None and (pens != glyph_set.transparent).mean() >= 0.75:
            picture[pens == box] = 0        # a font is drawn on anything: the box behind the letters goes
        atlas[y:y + height, x:x + width] = picture
        places[char] = (x, y)
    return atlas, places


def bmfont_text(face: str, picture: str, places: dict[str, tuple[int, int]], width: int = GLYPH,
                height: int = GLYPH) -> str:
    """AngelCode BMFont text format (.fnt), read by most game engines and bitmap font tools."""
    lines = [f'info face="{face}" size={height} bold=0 italic=0 charset="" unicode=1 stretchH=100 smooth=0 aa=1 '
             'padding=0,0,0,0 spacing=0,0',
             f"common lineHeight={height} base={height} scaleW={16 * width} scaleH={6 * height} pages=1 packed=0",
             f'page id=0 file="{picture}"',
             f"chars count={len(places)}"]
    for char, (x, y) in sorted(places.items(), key=lambda item: ord(item[0])):
        lines.append(f"char id={ord(char)} x={x} y={y} width={width} height={height} xoffset=0 yoffset=0 "
                     f"xadvance={width} page=0 chnl=15")
    return "\n".join(lines) + "\n"


def preview(atlas: np.ndarray, places: dict[str, tuple[int, int]], scale: int = 4, width: int = GLYPH,
            height: int = GLYPH) -> Image.Image:
    """The sample lines written with the font (characters it lacks left as gaps), on a dark background."""
    from .render import argb_to_image

    lines = [line for line in SAMPLE_LINES if sum(char in places for char in line if char != " ") > len(line) // 2]
    total_width = max(len(line) for line in lines) * width + 2 * GLYPH
    line_height = height + GLYPH
    total = len(lines) * line_height + GLYPH
    picture = Image.new("RGBA", (total_width, total), BACKDROP)
    glyphs = argb_to_image(atlas)
    for row, line in enumerate(lines):
        for column, char in enumerate(line):
            if char in places:
                x, y = places[char]
                cell = glyphs.crop((x, y, x + width, y + height))
                picture.alpha_composite(cell, (GLYPH + column * width, GLYPH + row * line_height))
    return picture.resize((total_width * scale, total * scale), Image.NEAREST)


def write_fonts(usage: FontUsage, fonts: list[Font], output: Path, title: str, scale: int) -> dict:
    """Write the text-layer sheet and, per font, its picture, .fnt and preview; return the report."""
    output.mkdir(parents=True, exist_ok=True)
    for old in list(output.glob("font*.png")) + list(output.glob("font*.fnt")) + list(output.glob("sheet_text_layer*.png")):
        old.unlink()
    files = []
    sheet = text_layer_sheet(usage, title, scale)
    if sheet is not None:
        render_sheet(sheet).save(output / "sheet_text_layer.png")
        files.append("sheet_text_layer.png")
    from .render import argb_to_image

    report_fonts = []
    for number, font in enumerate(fonts, start=1):
        colour = font_colour(usage, font)
        atlas, places = font_atlas(usage, font, colour)
        stem = f"font{number}"
        argb_to_image(atlas).save(output / f"{stem}.png")
        (output / f"{stem}.fnt").write_text(bmfont_text(f"{title} {stem}", f"{stem}.png", places, font.width, font.height),
                                            encoding="utf-8")
        preview(atlas, places, width=font.width, height=font.height).save(output / f"{stem}_preview.png")
        files += [f"{stem}.png", f"{stem}.fnt", f"{stem}_preview.png"]
        report_fonts.append({
            "file": f"{stem}.png",
            "glyph_set": font.glyph_set,
            "size": font.layout,
            "letters_code": font.letters,
            "letters_score": round(font.score, 3),
            "letters_seen": font.seen,
            "digits_code": font.digits,
            "digits_score": round(font.digit_score, 3),
            "ascii": font.ascii,
            "lowercase": font.lowercase is not None,
            "characters": len(font.characters),
            "colour": [f"{int(value):08X}" for value in usage.colours[colour]],
        })
    return {
        "family": usage.family,
        "layer": LAYER_NAMES[usage.family],
        "samples": usage.samples,
        "rotation": usage.rotation,
        "sets": {glyph_set.name: {"codes": len(glyph_set.pixels), "nonempty": int(glyph_set.nonempty.sum()),
                                  "seen": len({code for code, _ in usage.counts[glyph_set.name]})}
                 for glyph_set in usage.sets},
        "fonts": report_fonts,
        "files": files,
    }
