"""The corrections of `sprite_fixes` on Neo Geo objects.

A Neo Geo object is a layout (`neogeo_sheets.pattern_layout`): columns of tiles, each tile with its own palette and
flips. Its pose is the same list of tiles as for the other families, at full size and whatever the palettes, so the
corrections have the same form. They are applied to the scanned objects (`neogeo_sheets.Scan`), which can be saved:
correcting a sprite does not need the captured VRAM again.

Discards are different from the other families: an object takes in the partial copies of itself (a hut that scrolls in),
so it is left out only after that, together with them."""
from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

from .sprite_fixes import DISCARD, REMOVED, TILE, IndexBuilder, Pose, SpriteFixer, normalized

SCAN_FILE = "neogeo_scan.json.gz"       # work folder only
SCAN_VERSION = 1


@dataclass(frozen=True)
class Placed:
    """An object of a frame: its layout at a place of the screen. `full`: not shrunk by the hardware."""
    layout: tuple
    left: int
    top: int
    full: bool = True


def layout_tiles(layout: tuple) -> list[tuple]:
    """(code, x, y, flips) of the tiles of a layout, the first on top (later columns are drawn over the earlier)."""
    return [(tile[0], x, y + TILE * slot, int(tile[2]) | int(tile[3]) << 1)
            for x, y, tiles in reversed(layout) for slot, tile in enumerate(tiles) if tile is not None]


def layout_blocks(layout: tuple) -> list[list]:
    """The blocks of the sheet index: the tiles of a column with the same palette, [palette, [code, x, y, flips], ...]."""
    blocks = []
    for x, y, tiles in reversed(layout):
        by_palette: dict[int, list] = {}
        for slot, tile in enumerate(tiles):
            if tile is not None:
                by_palette.setdefault(tile[1], []).append(
                    [tile[0], x, y + TILE * slot, int(tile[2]) | int(tile[3]) << 1])
        blocks += [[palette, *placed] for palette, placed in by_palette.items()]
    return blocks


def trimmed(parts) -> tuple[tuple, int, int]:
    """(layout, dx, dy): columns at any place without their empty ends, from the top left tile; drawing order kept."""
    kept = []
    for x, y, tiles in parts:
        filled = [slot for slot, tile in enumerate(tiles) if tile is not None]
        if filled:
            kept.append((x, y + TILE * filled[0], tuple(tiles[filled[0]:filled[-1] + 1])))
    left, top = min(part[0] for part in kept), min(part[1] for part in kept)
    return tuple((x - left, y - top, tiles) for x, y, tiles in kept), left, top


class _PlacedObject:
    """What `SpriteFixer` needs to know of an object."""
    __slots__ = ("group", "pose", "tiles", "left", "top", "order")

    def __init__(self, placed: Placed, pose: Pose, order: int):
        self.group, self.pose, self.order = placed, pose, order
        self.tiles = pose                               # only counted
        # a shrunk object is as far from the others as its zoom wants: it takes no part in a join
        self.left = placed.left if placed.full else float("nan")
        self.top = placed.top if placed.full else float("nan")


class NeoGeoFixer(SpriteFixer):
    """`apply` takes and returns a list of `Placed`, in drawing order (the last on top)."""

    def __init__(self, fixes: list[dict]):
        super().__init__(fixes, bool)
        self.poses: dict[tuple, Pose] = {}
        self.discards = {pose: number for number, kind, _, actions in self.rules if kind == DISCARD for pose in actions}
        self.rules = [rule for rule in self.rules if rule[1] != DISCARD]
        self.wanted = {pose for *_, actions in self.rules for pose in actions}

    def pose(self, layout: tuple) -> Pose:
        pose = self.poses.get(layout)
        if pose is None:
            pose = self.poses[layout] = normalized(layout_tiles(layout))
        return pose

    def apply(self, groups: list) -> list:
        if self.wanted.isdisjoint([self.pose(placed.layout) for placed in groups]):
            return groups
        return super().apply(groups)

    def _objects(self, groups: list) -> list:
        return [_PlacedObject(placed, self.pose(placed.layout), order) for order, placed in enumerate(groups)]

    def _merge(self, item, part):
        under, over = sorted((item, part), key=lambda one: one.order)
        parts = [(x + one.group.left, y + one.group.top, tiles)
                 for one in (under, over) for x, y, tiles in one.group.layout]
        layout, left, top = trimmed(parts)
        return _PlacedObject(Placed(layout, left, top), self.pose(layout), over.order)

    def _split(self, item, piece_of: dict) -> list:
        placed: Placed = item.group
        owner = [[None if tile is None else piece_of.get((tile[0], x, y + TILE * slot, int(tile[2]) | int(tile[3]) << 1))
                  for slot, tile in enumerate(tiles)] for x, y, tiles in placed.layout]
        pieces = []
        for piece in sorted({one for column in owner for one in column if one is not None} - {REMOVED}):
            layout, dx, dy = trimmed(
                (x, y, tuple(tile if one == piece else None for tile, one in zip(tiles, column)))
                for (x, y, tiles), column in zip(placed.layout, owner))
            pieces.append(_PlacedObject(replace(placed, layout=layout, left=placed.left + dx, top=placed.top + dy),
                                        self.pose(layout), item.order))
        return pieces

    def discarded(self, layouts) -> set:
        """The layouts to leave out of the sheets."""
        found = set()
        for layout in layouts:
            number = self.discards.get(self.pose(layout))
            if number is not None:
                self.hits[number] += 1
                found.add(layout)
        return found


class NeoGeoIndexBuilder(IndexBuilder):
    """The sheet index of Neo Geo objects: colours are palette numbers, the palettes are those of the frame."""

    FAMILY = "neogeo"

    def __init__(self, sessions: list, scan=None):
        super().__init__(sessions, bool)
        # the objects of the scan come first: their numbers do not depend on the corrections, so the sheets of a
        # level without corrections can stay as they are
        for frame in scan.frames if scan is not None else ():
            for one in frame.objects:
                if one.layout not in self.numbers:
                    self._number(one.layout, lambda: layout_blocks(one.layout))
        self.scanned = len(self.blocks)

    def level_digest(self, collection) -> str:
        """Identifies what the sprite sheets of a level show."""
        digest = hashlib.sha1()
        for layout, record in collection.objects.items():
            number = self.numbers[layout]
            # the number of an object made by a correction can be another object after the next correction
            digest.update(repr((number, layout if number >= self.scanned else None, record.frames, record.first_seen,
                                layout in collection.discarded)).encode())
            digest.update(record.colours.most_common(1)[0][0])
        return digest.hexdigest()

    def add_placed(self, session: int, frame: int, placed: list) -> None:
        record = {"session": session, "frame": frame, "palette": frame, "objects": []}
        for one in reversed(placed):                # the first is on top
            number = self._number(one.layout, lambda: layout_blocks(one.layout))
            record["objects"].append([number, one.left, one.top, 0])
            width = max(x for x, _, _ in one.layout) + TILE
            height = max(y + TILE * len(tiles) for _, y, tiles in one.layout)
            # moments with the object at full size are the good ones: only there its parts are in their place
            self._see(self.seen[number], record, one.full and one.left >= 0 and one.top >= 0
                      and one.left + width <= self.width and one.top + height <= self.height)


# --------------------------------------------------------------------------------------------------- saved scan
def scan_key(sessions: list, sample_every: int) -> str:
    """Identifies what a scan was made from."""
    stamps = []
    for session in sessions:
        status = (session.path / "manifest.json").stat()
        stamps.append([session.path.name, status.st_mtime_ns, status.st_size])
    return hashlib.sha1(json.dumps([SCAN_VERSION, sample_every, stamps]).encode()).hexdigest()


def save_scan(path: Path, key: str, scan) -> None:
    """The objects of the frames, without the scenery (its sheets do not depend on the corrections)."""
    numbers: dict[tuple, int] = {}
    frames = [[frame.order, frame.index, [
        [numbers.setdefault(one.layout, len(numbers)), one.left, one.top, int(one.full)] for one in frame.objects]]
        for frame in scan.frames]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=5) as file:
        file.write(json.dumps({"key": key, "layouts": list(numbers), "frames": frames}, separators=(",", ":")))
    temporary.replace(path)


def load_scan(path: Path, key: str):
    """The scan saved with the same key, None if there is none."""
    from .neogeo_sheets import Scan, ScannedFrame

    try:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            data = json.load(file)
        if data["key"] != key:
            return None
        layouts = [tuple((x, y, tuple(None if tile is None else tuple(tile) for tile in tiles))
                         for x, y, tiles in layout) for layout in data["layouts"]]
        return Scan([ScannedFrame(order, index, [Placed(layouts[number], left, top, bool(full))
                                                 for number, left, top, full in objects], [])
                     for order, index, objects in data["frames"]], set())
    except (OSError, EOFError, KeyError, IndexError, TypeError, ValueError):
        return None
