"""Corrections of wrong sprites, made by the user in the Sprite tab and applied at every generation of the sheets.

The automatic rules (`capcom_cps1.group_entries`, `PoseSplitter`) cannot get every object right. A correction names an
object by its *pose*: the non-empty ROM tiles, each with its place relative to the top left one and its flip bits,
whatever the colours. `local/<set>/sprite_fixes.json` holds a list of corrections, numbers only (no graphics):

- `split`: the pose holds several characters; `pieces` gives the character (0, 1, ...) of each tile of the pose,
  or REMOVED (-1) for what does not belong to it and is left out (a weapon on the ground beside a character);
- `join`: the pose lacks a part; `other` is the pose of the part, at `dx`, `dy` pixels from this one;
- `discard`: the pose is left out of the sheets.

They are applied in order, after the automatic grouping, so a correction can start from the result of an earlier one.
Each one also counts for the pose mirrored left to right. A group is what `capcom_cps1.group_entries` returns: a list
of (sprite list entry, [(tile, x, y), ...])."""
from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

from .i18n import tr

VERSION = 1
SPLIT, JOIN, DISCARD = "split", "join", "discard"
INDEX_FILE = "sprite_index.json.gz"     # next to the sheets: what is in each cell and where it was seen
TILE = 16
REMOVED = -1        # in the pieces of a split

Pose = tuple        # ((tile, x, y, flips), ...) sorted; flips: bit 0 = left to right, bit 1 = upside down


# ---------------------------------------------------------------------------------------------------------- poses
def normalized(tiles) -> Pose:
    """The pose of some tiles (code, x, y, flips) at any place."""
    left, top = min(tile[1] for tile in tiles), min(tile[2] for tile in tiles)
    return tuple(sorted((code, x - left, y - top, flips) for code, x, y, flips in tiles))


def pose_width(pose: Pose) -> int:
    return max(tile[1] for tile in pose) + TILE


def _flip_tile(tile, width: int) -> tuple:
    code, x, y, flips = tile
    return code, width - TILE - x, y, flips ^ 1


def mirrored(pose: Pose) -> Pose:
    width = pose_width(pose)
    return tuple(sorted(_flip_tile(tile, width) for tile in pose))


def group_tiles(group, nonempty) -> list[tuple]:
    """(tile, x, y, flips) of the non-empty tiles of a group, on the screen."""
    return [(code, x, y, (entry.attr >> 5) & 3) for entry, tiles in group for code, x, y in tiles if nonempty(code)]


# ---------------------------------------------------------------------------------------------------- corrections
def split_fix(pose: Pose, pieces: list[int]) -> dict:
    """`pieces`: the character of each tile of `pose`."""
    if len(pieces) != len(pose) or len(set(pieces)) < 2:
        raise ValueError(tr("A split needs at least two characters"))
    return {"type": SPLIT, "pose": [list(tile) for tile in pose], "pieces": list(pieces)}


def join_fixes(tiles, others) -> list[dict]:
    """Corrections that attach `others` (lists of tiles in the same coordinates as `tiles`) one after the other."""
    fixes, current = [], list(tiles)
    for other in others:
        fixes.append({
            "type": JOIN, "pose": [list(tile) for tile in normalized(current)],
            "other": [list(tile) for tile in normalized(other)],
            "dx": min(tile[1] for tile in other) - min(tile[1] for tile in current),
            "dy": min(tile[2] for tile in other) - min(tile[2] for tile in current),
        })
        current += list(other)
    return fixes


def discard_fix(pose: Pose) -> dict:
    return {"type": DISCARD, "pose": [list(tile) for tile in pose]}


def fix_pose(fix: dict, key: str = "pose") -> Pose:
    return tuple(tuple(int(value) for value in tile) for tile in fix[key])


def fix_key(fix: dict) -> Pose:
    """One key for a pose and its mirror image."""
    pose = tuple(sorted(fix_pose(fix)))
    return min(pose, mirrored(pose))


def fix_results(fix: dict) -> set[Pose]:
    """What a correction makes, comparable with `SheetIndex.key`."""
    pose = fix_pose(fix)
    if fix["type"] == JOIN:
        dx, dy = int(fix["dx"]), int(fix["dy"])
        groups = [[*pose, *((code, x + dx, y + dy, flips) for code, x, y, flips in fix_pose(fix, "other"))]]
    elif fix["type"] == SPLIT:
        pieces: dict[int, list] = {}
        for tile, piece in zip(pose, fix["pieces"]):
            pieces.setdefault(piece, []).append(tile)
        pieces.pop(REMOVED, None)
        groups = list(pieces.values())
    else:
        groups = []
    poses = [normalized(group) for group in groups]
    return {min(made, mirrored(made)) for made in poses}


def check_fix(fix) -> None:
    """Raise ValueError unless `fix` is a well-formed correction."""
    try:
        kind, pose = fix["type"], fix_pose(fix)
        good = kind in (SPLIT, JOIN, DISCARD) and bool(pose) and all(len(tile) == 4 for tile in pose)
        if kind == SPLIT:
            good = good and len(fix["pieces"]) == len(pose) and len(set(fix["pieces"])) > 1
        elif kind == JOIN:
            other = fix_pose(fix, "other")
            good = good and bool(other) and all(len(tile) == 4 for tile in other)
            int(fix["dx"]), int(fix["dy"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(tr("invalid correction")) from exc
    if not good:
        raise ValueError(tr("invalid correction"))


def load_fixes(path: Path | None) -> list[dict]:
    if path is None or not Path(path).is_file():
        return []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        fixes = data["fixes"]
        for fix in fixes:
            check_fix(fix)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(tr("{file}: not a valid list of sprite corrections").format(file=path)) from exc
    return fixes


def save_fixes(path: Path, fixes: list[dict]) -> None:
    """One correction per line; no corrections left = no file."""
    path = Path(path)
    if not fixes:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ",\n".join("  " + json.dumps(fix, separators=(",", ":")) for fix in fixes)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(f'{{"version": {VERSION}, "fixes": [\n{lines}\n]}}\n', encoding="utf-8")
    temporary.replace(path)


def fixes_digest(fixes: list[dict]) -> str:
    """Identifies a list of corrections: the sheets remember which one they were made with."""
    return hashlib.sha1(json.dumps(fixes, sort_keys=True).encode()).hexdigest()[:16]


def game_fixes(setname: str, parent: str | None = None) -> list[dict]:
    """The corrections of a game (local, then community; the parent's for a clone without its own)."""
    from . import game_data

    for name in (setname, parent):
        path = game_data.find_game_file(name, game_data.SPRITE_FIXES_FILE) if name else None
        if path is not None:
            return load_fixes(path)
    return []


class _Object:
    __slots__ = ("group", "tiles", "left", "top", "_pose")

    def __init__(self, group, nonempty):
        self.group = group
        self.tiles = group_tiles(group, nonempty)
        self.left = min((tile[1] for tile in self.tiles), default=0)
        self.top = min((tile[2] for tile in self.tiles), default=0)
        self._pose = None

    @property
    def pose(self) -> Pose:
        if self._pose is None:
            self._pose = normalized(self.tiles) if self.tiles else ()
        return self._pose


class SpriteFixer:
    """Applies the corrections of a game to the objects of a frame; `hits[number]` = objects corrected."""

    def __init__(self, fixes: list[dict], nonempty):
        self.nonempty = nonempty
        self.hits: Counter[int] = Counter()
        self.rules = [self._rule(number, fix) for number, fix in enumerate(fixes)]

    @staticmethod
    def _rule(number: int, fix: dict) -> tuple:
        pose = fix_pose(fix)
        width = pose_width(pose)
        # pose -> what to do with it, for the pose and its mirror image
        if fix["type"] == SPLIT:
            actions = {
                tuple(sorted(_flip_tile(tile, width) for tile in pose)):
                    {_flip_tile(tile, width): piece for tile, piece in zip(pose, fix["pieces"])},
                tuple(sorted(pose)): dict(zip(pose, fix["pieces"])),
            }
        elif fix["type"] == JOIN:
            other, dx, dy = tuple(sorted(fix_pose(fix, "other"))), int(fix["dx"]), int(fix["dy"])
            actions = {mirrored(pose): (mirrored(other), width - pose_width(other) - dx, dy),
                       tuple(sorted(pose)): (other, dx, dy)}
        else:
            actions = {mirrored(pose): None, tuple(sorted(pose)): None}
        return number, fix["type"], len(pose), actions

    def take_discards(self) -> dict[Pose, int]:
        """pose -> number of the corrections that discard it, no longer applied by `apply` (for the families where an
        object first takes in the partial copies of itself)."""
        discards = {pose: number for number, kind, _, actions in self.rules if kind == DISCARD for pose in actions}
        self.rules = [rule for rule in self.rules if rule[1] != DISCARD]
        return discards

    def _objects(self, groups: list) -> list:
        return [_Object(group, self.nonempty) for group in groups]

    def _merge(self, item: _Object, part: _Object) -> _Object:
        return _Object(sorted(item.group + part.group, key=lambda entry: entry[0].index), self.nonempty)  # first = on top

    def apply(self, groups: list) -> list:
        if not self.rules or not groups:
            return groups
        objects = self._objects(groups)
        for number, kind, size, actions in self.rules:
            found = [item for item in objects if len(item.tiles) == size and item.pose in actions]
            for item in found:
                place = next((index for index, current in enumerate(objects) if current is item), None)
                if place is None:       # already taken by another object of this same rule
                    continue
                if kind == DISCARD:
                    del objects[place]
                elif kind == SPLIT:
                    objects[place:place + 1] = self._split(item, actions[item.pose])
                else:
                    other, dx, dy = actions[item.pose]
                    part = next((current for current in objects if current is not item
                                 and len(current.tiles) == len(other) and current.left - item.left == dx
                                 and current.top - item.top == dy and current.pose == other), None)
                    if part is None:
                        continue
                    objects[place] = self._merge(item, part)
                    objects = [current for current in objects if current is not part]
                self.hits[number] += 1
        return [item.group for item in objects]

    def _split(self, item: _Object, piece_of: dict) -> list[_Object]:
        pieces: dict[int, list] = {}
        for entry in item.group:
            votes = Counter(piece_of.get((code, x - item.left, y - item.top, flips))
                            for code, x, y, flips in group_tiles([entry], self.nonempty))
            if votes:                   # a block of empty tiles only belongs to nobody
                pieces.setdefault(votes.most_common(1)[0][0], []).append(entry)
        pieces.pop(REMOVED, None)
        return [_Object(entries, self.nonempty) for entries in pieces.values()]


# --------------------------------------------------------------------------------------------------- sheet index
class IndexBuilder:
    """Collects, while the sheets are made, what the correction windows need: the blocks of each object and the other
    objects drawn in a few of the frames where it was seen."""

    OCCURRENCES = 4         # frames kept for each object...
    FRAME_GAP = 60          # ...at least this far from each other
    FAMILY = "cps"          # how the colours and the graphics are to be read (see sprite_fix_view)
    TILE = TILE

    def __init__(self, sessions: list, nonempty):
        self.names = [session.path.name for session in sessions]
        screen = sessions[0].manifest["screen"]
        self.width, self.height = int(screen["width"]), int(screen["height"])
        self.setname = str(sessions[0].manifest.get("setname") or "")
        self.nonempty = nonempty
        self.numbers: dict[tuple, int] = {}         # pattern of the sheet pipeline -> object number
        self.blocks: list[list] = []                # object -> [[colour offset, [tile, x, y, flips], ...], ...]
        self.seen: list[list] = []                  # object -> [(frame record, whole on the screen), ...]
        self.files: dict[str, dict] = {}
        self.rotation = 0                           # clockwise degrees the pictures of the sheets were turned

    def add_frame(self, session: int, frame: int, palette: int, objects: list) -> None:
        """`objects`: (pattern, group, colour group) of everything drawn, in list order (the first is on top)."""
        record = {"session": session, "frame": frame, "palette": palette, "objects": []}
        for pattern, group, color in objects:
            tiles = group_tiles(group, self.nonempty)
            left, top = min(tile[1] for tile in tiles), min(tile[2] for tile in tiles)

            def blocks() -> list:
                placed = [(entry, group_tiles([entry], self.nonempty)) for entry in group]
                return [[((entry[0].attr & 0x1F) - color) & 0x1F,
                         *([code, x - left, y - top, flips] for code, x, y, flips in found)]
                        for entry, found in placed if found]

            number = self._number(pattern, blocks)
            record["objects"].append([number, left, top, color])
            whole = (left >= 0 and top >= 0 and max(tile[1] for tile in tiles) + self.TILE <= self.width
                     and max(tile[2] for tile in tiles) + self.TILE <= self.height)
            self._see(self.seen[number], record, whole)

    def _number(self, pattern: tuple, blocks) -> int:
        """The number of an object; `blocks`: makes its blocks the first time."""
        number = self.numbers.get(pattern)
        if number is None:
            number = self.numbers[pattern] = len(self.blocks)
            self.blocks.append(blocks())
            self.seen.append([])
        return number

    def _see(self, seen: list, record: dict, whole: bool) -> None:
        if any(other is record or other["session"] == record["session"]
               and abs(other["frame"] - record["frame"]) < self.FRAME_GAP and kept >= whole
               for other, kept in seen):
            return
        if len(seen) < self.OCCURRENCES:
            seen.append((record, whole))
        elif whole:
            cut = next((place for place, (_, kept) in enumerate(seen) if not kept), None)
            if cut is not None:
                seen[cut] = (record, whole)

    def extra(self) -> dict:
        """What else the family needs in the index."""
        return {}

    def save(self, path: Path, fixes: list[dict]) -> None:
        shown = {cell[4] for sheet in self.files.values() for cell in sheet["cells"]}
        frames, places = [], {}
        seen = {}
        for number in sorted(shown):
            for record, _ in sorted(self.seen[number], key=lambda item: not item[1]):
                if id(record) not in places:
                    places[id(record)] = len(frames)
                    frames.append(record)
                seen.setdefault(str(number), []).append(places[id(record)])
        drawn = shown.union(item[0] for record in frames for item in record["objects"])
        blocks = [found if number in drawn else [] for number, found in enumerate(self.blocks)]
        data = {"version": VERSION, "family": self.FAMILY, "tile": self.TILE, "setname": self.setname,
                "fixes": fixes_digest(fixes), "sessions": self.names, "screen": [self.width, self.height], "rotation": self.rotation,
                "sheets": self.files, "objects": blocks, "seen": seen, "frames": frames, **self.extra()}
        with gzip.open(path, "wt", encoding="utf-8", compresslevel=6) as file:
            file.write(json.dumps(data, separators=(",", ":")))     # ten times faster than json.dump


class SheetIndex:
    """The index saved next to the published sheets."""

    def __init__(self, data: dict):
        self.setname: str = data["setname"]
        self.family: str = data.get("family", "cps")
        self.tile = int(data.get("tile", TILE))         # side of the tiles of the poses, in pixels
        self.graphics: dict = data.get("graphics", {})  # tile -> its graphics, where no ROM holds them
        self.color_mask = 0xFF if data.get("family") == "neogeo" else 0x1F
        self.fixes: str = data["fixes"]          # fixes_digest of the corrections applied
        self.sessions: list[str] = data["sessions"]
        self.screen = tuple(data["screen"])
        self.rotation = int(data.get("rotation", 0))    # tiles and screen are as in video memory, the sheets turned
        self.sheets: dict[str, dict] = data["sheets"]
        self.objects: list[list] = data["objects"]
        self.frames: list[dict] = data["frames"]
        self.seen = {int(number): frames for number, frames in data["seen"].items()}
        self._poses: dict[int, Pose] = {}

    @classmethod
    def load(cls, sprites_dir: Path) -> "SheetIndex | None":
        path = Path(sprites_dir) / INDEX_FILE
        try:
            with gzip.open(path, "rt", encoding="utf-8") as file:
                return cls(json.load(file))
        except (OSError, EOFError, KeyError, TypeError, ValueError):
            return None

    def cell_at(self, sheet: str, x: int, y: int) -> list | None:
        """The cell ([x, y, width, height, object]) of `sheet` (path relative to the sprites folder, with /) at pixel x, y."""
        for cell in self.sheets.get(sheet, {}).get("cells", ()):
            if cell[0] <= x < cell[0] + cell[2] and cell[1] <= y < cell[1] + cell[3]:
                return cell
        return None

    def find(self, keys: set[Pose]) -> list[tuple[str, list]]:
        """(sheet, cell) of the sprites with these keys, in sheet order."""
        numbers = {number for number in range(len(self.objects)) if self.objects[number] and self.key(number) in keys}
        return [(name, cell) for name, sheet in self.sheets.items() for cell in sheet["cells"] if cell[4] in numbers]

    def tiles(self, number: int) -> list[tuple]:
        """Tiles (code, x, y, flips) of an object in drawing order, block after block (the first is on top)."""
        return [tuple(tile) for block in self.objects[number] for tile in block[1:]]

    def pose(self, number: int) -> Pose:
        if number not in self._poses:
            self._poses[number] = normalized(self.tiles(number))
        return self._poses[number]

    def key(self, number: int) -> Pose:
        """Comparable with `fix_key`."""
        pose = self.pose(number)
        return min(pose, mirrored(pose))
