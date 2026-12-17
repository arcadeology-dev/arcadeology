"""Mega Drive: the objects of every frame of a dense capture (VRAM saved at every frame) as `animations.Item`s.

Same interface as `neogeo_animations.NeoGeoObjects`. The graphics live in the VRAM, rewritten by the game as it
needs them, so a pattern is a picture (palette line * 16 + pen of every pixel), never a tile number. An entity is a
group of the sprite list as in the sheets (`megadrive_sheets.group_sprites`: consecutive sprites of one palette line
and one block of VRAM tiles that touch); its parts are its sprites (the hero's torso and legs), each with its place
relative to the entity's feet. The VRAM of a frame is on screen two frames later (`SCREENSHOT_LAG_FRAMES`).
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from . import megadrive_sheets as ms
from .animations import Item
from .boards import sega_megadrive as md
from .megadrive_fixes import MegaDriveFixer, TileCodes, entry_sprites, group_pose
from .progress import ProgressReporter
from .sprite_fixes import game_fixes


def is_megadrive_session(session) -> bool:
    return session.manifest.get("family") == "megadrive" or session.has_item(md.ITEM_REGS)


def missing_data(session) -> list[str]:
    return [tag for tag in md.SESSION_ITEMS if not session.has_item(tag)]


def dense(session) -> bool:
    """The VRAM saved at every frame (a stretch captured with -ShareEvery 1)."""
    items = {item["tag"]: item for item in session.manifest.get("frame_items", [])}
    return items.get(md.ITEM_VRAM, {}).get("every", 1) == 1


class MegaDriveObjects:
    """Objects of a dense Mega Drive session, frame by frame; `layouts[pattern]` is a pattern's pens."""

    shot_lag = md.SCREENSHOT_LAG_FRAMES     # a screenshot of frame index i shows the VRAM of index i - shot_lag

    def __init__(self, session, grouping: str | None = None):
        self.session = session
        self.frames = md.MegaDriveSessionFrames(session)
        # the game's profile decides how sprites form one object, as for its sprite sheets
        self.grouping = grouping or ms.profile_grouping(str(session.manifest.get("setname")))
        fixes = game_fixes(str(session.manifest.get("setname")), session.manifest.get("parent"))
        self.fixer = MegaDriveFixer(fixes) if fixes else None       # the corrections made by the user
        self.codes = TileCodes()
        self.layouts: list[np.ndarray] = []
        self._ids: dict[tuple, int] = {}
        # colours of each pattern: how many frames showed it with each CRAM content. A pose is drawn with its most
        # frequent colours, as in the sprite sheets: the frame of its first example may be in a fade (an intro
        # fading in from black) or in a flash.
        self._cram = self.frames.items[md.ITEM_CRAM]
        self._colours: dict[int, Counter] = {}

    def indexes(self) -> list[int]:
        vram = self.frames.items[md.ITEM_VRAM]
        if hasattr(vram, "frame_indexes"):
            return [index for index in vram.frame_indexes() if self.frames.has(index)]
        return [index for index in range(len(vram)) if self.frames.has(index)]

    def pattern(self, pens: np.ndarray) -> int:
        key = ms.pens_key(pens)
        pattern = self._ids.get(key)
        if pattern is None:
            pattern = self._ids[key] = len(self.layouts)
            self.layouts.append(pens.copy())
        return pattern

    def collect(self, first: int = 0, last: int | None = None, label: str = "") -> list[tuple[int, list[Item]]]:
        return list(self.iter_frames(first, last, label))

    def iter_frames(self, first: int = 0, last: int | None = None, label: str = ""):
        """(frame index, items) one frame at a time (nothing kept: see `animations.collect`)."""
        indexes = [index for index in self.indexes() if index >= first and (last is None or index <= last)]
        progress = ProgressReporter(len(indexes), label)
        for index in indexes:
            progress.advance()
            frame = self.frames.frame(index)
            if not frame.display_enabled:
                yield index, []
                continue
            tiles = md.decode_tiles(frame.vram)
            images: dict = {}
            items = []
            colours = self._cram.block_id(index) if hasattr(self._cram, "block_id") else None
            sprites = ms.visible_sprites(frame)
            groups = ms.group_sprites(sprites, tiles, images, self.grouping, self.frames.owners(index))
            if self.fixer is not None:
                groups = self._corrected(groups, sprites, np.asarray(frame.vram, dtype=np.uint16))
            for group in groups:
                item = self._item(group, tiles, images)
                if item is not None:
                    items.append(item)
                    if colours is not None:
                        for pattern in (item.pattern, *(part[0] for part in item.parts)):
                            self._colours.setdefault(pattern, Counter())[colours] += 1
            yield index, items

    def _corrected(self, groups: list, sprites: list, vram: np.ndarray) -> list:
        """The groups with the corrections, as in the sheets (an entity is an object of the sheets)."""
        places = {sprite.index: place for place, sprite in enumerate(sprites)}
        entries = self.fixer.apply([self.codes.entries(group, places, vram) for group in groups])
        return [entry_sprites(group) for group in entries
                if not any(code for _, tiles in group for code, _, _ in tiles)
                or group_pose(group) not in self.fixer.discards]

    def _item(self, group: list, tiles: np.ndarray, images: dict) -> Item | None:
        pens, x0, y0 = ms.placed_group_pens(group, tiles, images)
        if not pens.size:
            return None
        h, w = pens.shape
        x1, y1 = x0 + w, y0 + h
        parts = []
        if len(group) > 1:
            placed = [ms.placed_group_pens([sprite], tiles, images) for sprite in group]
            for part, left, top in sorted((entry for entry in placed if entry[0].size), key=lambda entry: entry[1]):
                ph, pw = part.shape
                parts.append((self.pattern(part), (2 * left + pw - x0 - x1) // 2, top + ph - y1))
        lines = frozenset(int(line) for line in np.unique(pens[pens % 16 != 0] // 16))
        return Item(self.pattern(pens), x0, y0, w, h, lines, tuple(parts))

    def render(self, pattern: int, index: int) -> np.ndarray:
        """(h, w) ARGB of a pattern with its most frequent colours (CRAM); those of frame `index` if never counted."""
        pens = self.layouts[pattern]
        counts = self._colours.get(pattern)
        cram = self._cram.blocks[counts.most_common(1)[0][0]] if counts else self.frames.frame(index).cram
        rgb = md.cram_rgb(np.asarray(cram).view("<u2")).astype(np.uint32)
        table = 0xFF000000 | (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]
        return np.where(pens % 16 != 0, table[pens % 64], 0).astype(np.uint32)
