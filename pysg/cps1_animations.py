"""CPS-1: the objects of every frame of a dense capture (sprite list saved at every frame) as `animations.Item`s.

Same interface as `cps2_animations.Cps2Objects`, which it reuses for patterns, parts and pictures. CPS-1 games draw
a character as a run of consecutive sprite list entries (Final Fight: one 16x16 entry per tile): the runs found by
`capcom_cps1.group_entries` are the parts, and an entity is the union of the parts of one colour group that touch
(`cps2_animations.entities`). With the "contact" object grouping of the game's profile (Cadillacs and Dinosaurs:
blocks off the 16-pixel grid) every entry is a part with its own colour and an entity
is an object found by `group_entries`. The sprite list of a frame is shown one frame later (`STATE_LAG_FRAMES`, validated at
100% on Final Fight), with the palette of the frame it is shown on.
"""
from __future__ import annotations

import numpy as np

from .boards import capcom_cps1 as cps1
from .boards import capcom_cps2 as cps2
from .animation_fixes import AnimationFixer, changed
from .cps2_animations import Cps2Objects, corrected_entities, entities
from .i18n import tr
from .sprite_fixes import SpriteFixer, game_fixes


def is_cps1_session(session) -> bool:
    return session.manifest.get("family") == "cps1" or session.has_item(cps1.SPRITE_LIST_ITEM)


def missing_data(session) -> list[str]:
    """What a CPS-1 session lacks for animations (empty = nothing)."""
    return [tag for tag in cps1.SESSION_ITEMS if not session.has_item(tag)]


def dense(session) -> bool:
    """The sprite list saved at every frame (a stretch captured with -ShareEvery 1)."""
    items = {item["tag"]: item for item in session.manifest.get("frame_items", [])}
    return items.get(cps1.SPRITE_LIST_ITEM, {}).get("every", 1) == 1


class Cps1Objects(Cps2Objects):
    """Objects of a dense CPS-1 session, frame by frame; `layouts[pattern]` renders a pattern."""

    shot_lag = cps1.STATE_LAG_FRAMES
    grouping = cps1.GROUPING_GRID
    linked: dict[int, int] = {}
    fixer = None                                    # contact grouping: the corrections made by the user
    poses: "cps1.PoseSplitter | None" = None        # contact grouping: learned at the first frame read

    def __init__(self, session):
        self.session = session
        manifest = session.manifest
        self.config = cps1.game_config(manifest["setname"], manifest.get("parent"))
        if not self.config.supported:
            raise SystemExit(f"{manifest['setname']}: bootleg or hack CPS-1 set, not supported")
        self.tiles = cps2.decode(session.region(cps2.GFX_REGION), cps2.SPRITE_LAYOUT)
        self.codes = cps1.code_table(self.config, "sprites")
        self._empty: dict[int, bool] = {}
        self.objects = session.item_frames(cps1.SPRITE_LIST_ITEM)
        self.grouping = cps1.profile_grouping(manifest["setname"], manifest.get("parent"))
        self.linked = cps1.profile_linked_colors(manifest["setname"], manifest.get("parent"))
        fixes = game_fixes(manifest["setname"], manifest.get("parent"))
        if fixes and self.grouping == cps1.GROUPING_CONTACT:
            self.fixer = SpriteFixer(fixes, self._drawn)        # an entity is an object of the sheets
        elif fixes:
            self.corrections = AnimationFixer(fixes, self._drawn)
        flipped = cps1.flipped_samples(session)
        if flipped:     # positions upside down: movements reversed, clicks on the screenshots off
            print(tr(cps1.FLIP_WARNING).format(session=session.path.name, count=flipped))
        screen = manifest["screen"]
        self.width, self.height = int(screen["width"]), int(screen["height"])
        self.layouts: list[tuple] = []
        self._ids: dict[tuple, int] = {}

    def _drawn(self, tile: int) -> bool:
        return tile < len(self.tiles) and not self.empty(tile)

    def indexes(self) -> list[int]:
        from .session import share_has_frame

        count = len(self.objects)
        return [index for index in range(count) if share_has_frame(self.objects, index)]

    def entries(self, index: int) -> list[tuple[int, bool, bool, tuple]]:
        return [part for group in self._groups(index) for part in group]

    def frame_groups(self, index: int) -> list[list]:
        if self.grouping == cps1.GROUPING_CONTACT:
            return self._groups(index)
        if self.corrections is None or index >= len(self.objects):
            return entities(self.entries(index))
        runs = self._runs(index)
        units = self.corrections.apply(runs)
        if not changed(units, sum(len(run) for run in runs)):
            return entities(self.entries(index))
        unit_of, entries = {}, []
        for unit in reversed(units):                # the first run is on top
            looks: dict[int, list] = {}             # a joined object can have pieces of several colours and flips
            for entry in unit.group:
                looks.setdefault(entry[0].attr & 0x7F, []).append(entry)
            for part in self._parts(list(looks.values())):
                unit_of[id(part)] = unit
                entries.append(part)
        return corrected_entities(entities(entries), unit_of)

    def _runs(self, index: int) -> list:
        """The sprite list entries of frame `index`, joined by `capcom_cps1.group_entries`."""
        entries = []
        for sprite in cps1.sprite_list(np.asarray(self.objects[index])):
            if not (sprite.x or sprite.y or sprite.code or sprite.attr):
                continue
            code = int(self.codes[sprite.code & 0xFFFF])     # the bank mapper, then the tiles of the block
            if code >= 0:
                entries.append((sprite, cps1.unwrapped_tiles(cps1.sprite_tiles(sprite, code))))
        return cps1.group_entries(entries, self.grouping, self.linked)

    def _groups(self, index: int) -> list[list[tuple[int, bool, bool, tuple]]]:
        """The visible parts of frame `index`, in sprite list order: (colour group, flip x, flip y, ((code, x, y),
        ...)) with screen coordinates (MAME draws the 9-bit positions
        into its bitmap without wrapping: a tile partly left of the screen has a raw x of 49-63); empty, unmapped and off-screen tiles left out. A part is a run of
        entries joined by `capcom_cps1.group_entries`; MAME draws the first entry on top, so the list is reversed
        (the animations draw later entries on top)."""
        if index >= len(self.objects):
            return []
        contact = self.grouping == cps1.GROUPING_CONTACT
        result = []
        runs = self._runs(index)
        if contact:
            if self.poses is None:
                poses = cps1.PoseSplitter(self._drawn, self.width, self.height)
                for number in self.indexes():
                    poses.learn(self._runs(number))
                self.poses = poses
            runs = self.poses.split(runs)
        if self.fixer is not None:
            runs = self.fixer.apply(runs)
        for run in runs:
            # grid: the run is one part; contact: every entry of the run is a part with its own colour group
            parts = self._parts([[entry] for entry in run] if contact else [run])
            if parts:
                result.append(parts)
        result.reverse()
        if not contact:     # one part per run: entities() joins them
            return [[part] for group in result for part in group]
        return result

    def _parts(self, pieces: list) -> list[tuple[int, bool, bool, tuple]]:
        """The visible parts drawn by `pieces` (lists of sprite list entries), the last on top."""
        parts = []
        for piece in pieces:
            attr = piece[0][0].attr
            tiles = []
            for _, sprite_tiles in piece:
                for code, x, y in sprite_tiles:
                    if code >= len(self.tiles) or self.empty(code):
                        continue
                    if -16 < x < self.width and -16 < y < self.height:
                        tiles.append((code, x, y))
            if tiles:
                parts.append((attr & 0x1F, bool(attr & 0x20), bool(attr & 0x40), tuple(tiles)))
        parts.reverse()
        return parts
