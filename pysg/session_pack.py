"""Session format v2: the big per-frame files of a capture stored compressed, read back transparently by Session.

The spritegrab plugin writes raw files (one fixed-size row per saved frame); `pack_session` then converts them:

- row files (`.bin`, at least MIN_PACK_BYTES, rows larger than SMALL_ROW_BYTES) -> `.sgz`: chunks of about
  CHUNK_BYTES, each row stored as the XOR with the previous row of its chunk (video memory changes little from
  frame to frame) and compressed with zlib; the first row of a chunk is whole, so any row is read by
  decompressing one chunk. Delta is chosen per file (palettes compress better without it);
- `palettes.bin` -> `palettes.sgz` (same format, manifest key `palettes_file`);
- ROM regions -> `regions/<tag>.zlib` (one zlib stream);
- screenshots `shots/<n>.argb` -> `shots/<n>.png` (lossless; RGB when every alpha is 255).

Every packed file is read back and compared with the raw one before the manifest points to it; only then are the
raw files deleted. Sessions already packed (or partly) are completed, never packed twice.
"""
from __future__ import annotations

import json
import os
import struct
import zlib
from pathlib import Path

import numpy as np

MAGIC = b"SGZ1"
VERSION = 1
FLAG_DELTA = 1
HEADER = struct.Struct("<4sIIIII")          # magic, version, row size, rows, rows per chunk, flags
FOOTER = struct.Struct("<Q4s")              # offset of the chunk table, magic
CHUNK_BYTES = 4 << 20
LEVEL = 6
MIN_PACK_BYTES = 1 << 20                    # smaller files stay raw (a few KB of registers, per-frame reads)
SMALL_ROW_BYTES = 8                         # per-frame values (level, user mode): read directly by the app
PACK_VERSION = 1
ROW_LISTS = ("frame_shares", "frame_items", "sampled_frame_shares", "frame_reads")


# --- .sgz row files ---------------------------------------------------------------------------------------------

def _delta(chunk: np.ndarray) -> np.ndarray:
    """Each row XOR the previous row (the first row stays whole)."""
    out = chunk.copy()
    out[1:] = chunk[1:] ^ chunk[:-1]
    return out


def _undelta(chunk: np.ndarray) -> np.ndarray:
    """Inverse of _delta. A row-by-row loop on 64-bit words: np.bitwise_xor.accumulate along the rows took 76 ms
    for a 4 MB chunk (more than the decompression), this takes a few."""
    out = chunk.copy()
    words = out.view(np.uint64) if out.shape[1] % 8 == 0 else out
    for row in range(1, len(words)):
        np.bitwise_xor(words[row], words[row - 1], out=words[row])
    return out


def write_rows(source: Path, target: Path, row_size: int, delta: bool | None = None) -> None:
    """Write the whole rows of the raw file `source` to `target` (.sgz). delta None = the better of the two on the
    first chunk."""
    rows = source.stat().st_size // row_size
    chunk_rows = max(1, min(rows or 1, CHUNK_BYTES // row_size))
    data = np.memmap(source, np.uint8, "r", shape=(rows, row_size)) if rows else np.zeros((0, row_size), np.uint8)
    if delta is None:
        first = np.array(data[:chunk_rows])
        delta = len(first) > 1 and len(zlib.compress(_delta(first).tobytes(), 1)) < len(zlib.compress(first.tobytes(), 1))
    temporary = target.with_name(target.name + ".tmp")
    offsets = []
    with open(temporary, "wb") as out:
        out.write(HEADER.pack(MAGIC, VERSION, row_size, rows, chunk_rows, FLAG_DELTA if delta else 0))
        for start in range(0, rows, chunk_rows):
            chunk = np.array(data[start:start + chunk_rows])
            offsets.append(out.tell())
            out.write(zlib.compress((_delta(chunk) if delta else chunk).tobytes(), LEVEL))
        offsets.append(out.tell())
        table = out.tell()
        out.write(np.asarray(offsets, dtype="<u8").tobytes())
        out.write(FOOTER.pack(table, MAGIC))
    del data
    os.replace(temporary, target)


class PackedRows:
    """Read-only (rows, row_size) uint8 view of a .sgz file: rows by index (decompressing one chunk, the last two
    kept), slices with step 1 as smaller views, np.asarray() for the whole array."""

    def __init__(self, path: Path, start: int = 0, stop: int | None = None, _info=None):
        self.path = Path(path)
        if _info is None:
            with open(self.path, "rb") as file:
                magic, version, row_size, rows, chunk_rows, flags = HEADER.unpack(file.read(HEADER.size))
                if magic != MAGIC or version != VERSION:
                    raise ValueError(f"{self.path}: not a packed session file")
                file.seek(-FOOTER.size, os.SEEK_END)
                table, end_magic = FOOTER.unpack(file.read(FOOTER.size))
                if end_magic != MAGIC:
                    raise ValueError(f"{self.path}: truncated packed file")
                chunks = (rows + chunk_rows - 1) // chunk_rows if rows else 0
                file.seek(table)
                offsets = np.frombuffer(file.read(8 * (chunks + 1)), dtype="<u8")
            _info = {"row_size": row_size, "rows": rows, "chunk_rows": chunk_rows, "delta": bool(flags & FLAG_DELTA),
                     "offsets": offsets, "cache": {}}
        self._info = _info
        total = _info["rows"]
        self.start = start
        self.stop = total if stop is None else max(start, min(stop, total))

    # array-like surface used by the engine
    @property
    def row_size(self) -> int:
        return self._info["row_size"]

    @property
    def shape(self) -> tuple[int, int]:
        return (len(self), self.row_size)

    dtype = np.dtype(np.uint8)
    ndim = 2

    @property
    def size(self) -> int:
        return len(self) * self.row_size

    def __len__(self) -> int:
        return self.stop - self.start

    def _chunk(self, number: int) -> np.ndarray:
        cache = self._info["cache"]
        chunk = cache.get(number)
        if chunk is None:
            offsets = self._info["offsets"]
            with open(self.path, "rb") as file:
                file.seek(int(offsets[number]))
                raw = zlib.decompress(file.read(int(offsets[number + 1] - offsets[number])))
            chunk = np.frombuffer(raw, np.uint8).reshape(-1, self.row_size)
            if self._info["delta"]:
                chunk = _undelta(chunk)
            chunk.flags.writeable = False
            if len(cache) >= 2:
                cache.pop(next(iter(cache)))
            cache[number] = chunk
        return chunk

    def _row(self, index: int) -> np.ndarray:
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(f"row {index} out of {len(self)}")
        row = self.start + index
        chunk_rows = self._info["chunk_rows"]
        return self._chunk(row // chunk_rows)[row % chunk_rows]

    def __getitem__(self, key):
        if isinstance(key, (int, np.integer)):
            return self._row(int(key))
        if isinstance(key, slice):
            start, stop, step = key.indices(len(self))
            if step == 1:
                return PackedRows(self.path, self.start + start, self.start + stop, self._info)
            return np.stack([self._row(i) for i in range(start, stop, step)]) if stop > start else \
                np.zeros((0, self.row_size), np.uint8)
        if isinstance(key, tuple):
            first, *rest = key
            rows = self[first]
            if isinstance(rows, PackedRows):
                return np.asarray(rows)[(slice(None), *rest)]
            return rows[tuple(rest)] if rows.ndim == 1 else rows[(slice(None), *rest)]
        raise TypeError(f"unsupported index {key!r}")

    def __iter__(self):
        for index in range(len(self)):
            yield self._row(index)

    def __array__(self, dtype=None, copy=None):
        whole = np.empty(self.shape, np.uint8)
        for index in range(len(self)):
            whole[index] = self._row(index)
        return whole if dtype is None else whole.astype(dtype)


# --- other files ------------------------------------------------------------------------------------------------

def write_zlib(source: Path, target: Path) -> None:
    temporary = target.with_name(target.name + ".tmp")
    packer = zlib.compressobj(LEVEL)
    with open(source, "rb") as raw, open(temporary, "wb") as out:
        while block := raw.read(CHUNK_BYTES):
            out.write(packer.compress(block))
        out.write(packer.flush())
    os.replace(temporary, target)


def read_zlib(path: Path) -> bytes:
    return zlib.decompress(Path(path).read_bytes())


def argb_to_png(argb: np.ndarray, target: Path) -> None:
    from PIL import Image

    channels = [(argb >> 16) & 255, (argb >> 8) & 255, argb & 255]
    alpha = argb >> 24
    mode = "RGB"
    if not (alpha == 255).all():
        channels.append(alpha)
        mode = "RGBA"
    temporary = target.with_name(target.name + ".tmp")
    Image.fromarray(np.stack(channels, -1).astype(np.uint8), mode).save(temporary, "PNG")
    os.replace(temporary, target)


def png_to_argb(path: Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as image:
        pixels = np.asarray(image.convert("RGBA") if image.mode not in ("RGB", "RGBA") else image).astype(np.uint32)
    alpha = pixels[..., 3] if pixels.shape[-1] == 4 else np.uint32(255)
    return (alpha << 24) | (pixels[..., 0] << 16) | (pixels[..., 1] << 8) | pixels[..., 2]


# --- whole sessions ---------------------------------------------------------------------------------------------

def _shot_to_png(shot: Path, width: int, height: int) -> Path:
    """Convert a raw screenshot to PNG next to it, checked pixel by pixel."""
    argb = np.fromfile(shot, dtype="<u4").reshape(height, width)
    png = shot.with_suffix(".png")
    argb_to_png(argb, png)
    if not np.array_equal(png_to_argb(png), argb):
        png.unlink()
        raise RuntimeError(f"{png}: PNG differs from {shot.name}")
    return png


def _same_rows(raw: Path, packed: Path, row_size: int) -> bool:
    rows = raw.stat().st_size // row_size
    reader = PackedRows(packed)
    if len(reader) != rows:
        return False
    if not rows:
        return True
    data = np.memmap(raw, np.uint8, "r", shape=(rows, row_size))
    try:
        step = reader._info["chunk_rows"]
        for start in range(0, rows, step):
            if not np.array_equal(np.asarray(reader[start:start + step]), data[start:start + step]):
                return False
        return True
    finally:
        del data


def _write_json(path: Path, value, lines: bool = False) -> None:
    temporary = path.with_name(path.name + ".tmp")
    text = "".join(json.dumps(entry) + "\n" for entry in value) if lines else json.dumps(value, indent=2)
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def session_is_packed(path: Path) -> bool:
    try:
        manifest = json.loads((Path(path) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return manifest.get("pack_version") == PACK_VERSION


def pack_session(path: Path, log=print, progress=None) -> tuple[int, int]:
    """Convert a raw session to format v2 in place; returns (bytes before, bytes after) of the converted files.

    progress(done, total) is called after each file."""
    path = Path(path)
    manifest_path = path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    frames_path = path / "frames.jsonl"
    frames = [json.loads(line) for line in frames_path.read_text(encoding="utf-8").splitlines() if line]

    jobs = []           # (kind, entry or index, raw path)
    for key in ROW_LISTS:
        for entry in manifest.get(key, []):
            file = entry.get("file", "")
            raw = path / file
            if (file.endswith(".bin") and raw.is_file() and int(entry.get("size", 0)) > SMALL_ROW_BYTES
                    and raw.stat().st_size >= MIN_PACK_BYTES):
                jobs.append(("rows", entry, raw))
    palettes = path / manifest.get("palettes_file", "palettes.bin")
    if palettes.suffix == ".bin" and palettes.is_file() and manifest.get("palette_entries"):
        jobs.append(("palettes", None, palettes))
    for entry in manifest.get("regions", []):
        raw = path / entry.get("file", "")
        if raw.suffix == ".bin" and raw.is_file():
            jobs.append(("region", entry, raw))
    shot_frames = [frame for frame in frames if str(frame.get("shot", "")).endswith(".argb")]
    width, height = (manifest.get("screen") or {}).get("width"), (manifest.get("screen") or {}).get("height")
    # screenshots frames.jsonl does not name (left by an earlier capture in the same folder): converted too
    referenced = {(path / frame["shot"]).resolve() for frame in shot_frames}
    loose = [shot for shot in sorted((path / "shots").glob("*.argb"))
             if shot.resolve() not in referenced and width and height and shot.stat().st_size == width * height * 4]
    if shot_frames or loose:
        jobs.append(("shots", None, None))
    if not jobs:
        if manifest.get("pack_version") != PACK_VERSION:
            manifest["pack_version"] = PACK_VERSION
            _write_json(manifest_path, manifest)
        return 0, 0

    before = after = 0
    remove: list[Path] = []
    for done, (kind, entry, raw) in enumerate(jobs, 1):
        if kind in ("rows", "palettes"):
            row_size = int(entry["size"]) if kind == "rows" else int(manifest["palette_entries"]) * 4
            target = raw.with_suffix(".sgz")
            write_rows(raw, target, row_size)
            if not _same_rows(raw, target, row_size):
                target.unlink()
                raise RuntimeError(f"{target}: packed rows differ from {raw.name}")
            if kind == "rows":
                entry["file"] = target.relative_to(path).as_posix()
            else:
                manifest["palettes_file"] = target.name
        elif kind == "region":
            target = raw.with_suffix(".zlib")
            write_zlib(raw, target)
            if read_zlib(target) != raw.read_bytes():
                target.unlink()
                raise RuntimeError(f"{target}: packed region differs from {raw.name}")
            entry["file"] = target.relative_to(path).as_posix()
        else:
            target = None
            for frame in shot_frames:
                shot = path / frame["shot"]
                if not shot.is_file():
                    continue
                png = _shot_to_png(shot, width, height)
                frame["shot"] = png.relative_to(path).as_posix()
                before += shot.stat().st_size
                after += png.stat().st_size
                remove.append(shot)
            for shot in loose:
                png = _shot_to_png(shot, width, height)
                before += shot.stat().st_size
                after += png.stat().st_size
                remove.append(shot)
        if target is not None:
            before += raw.stat().st_size
            after += target.stat().st_size
            remove.append(raw)
        if progress:
            progress(done, len(jobs))

    if shot_frames:
        _write_json(frames_path, frames, lines=True)
    manifest["pack_version"] = PACK_VERSION
    _write_json(manifest_path, manifest)
    for raw in remove:
        try:
            raw.unlink()
        except OSError as exc:
            log(f"{raw}: not removed ({exc})")
    return before, after
