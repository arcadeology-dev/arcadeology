"""Caricamento di una sessione prodotta dal plugin Lua spritegrab."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


class SparseShareFrames:
    """A per-frame share saved only every `every` frames from frame `phase` (1-based, as in frames.jsonl).

    Indexed like the dense share arrays (index 0 = frame 1); `has(index)` tells whether that frame was saved,
    reading a missing one raises KeyError."""

    def __init__(self, rows: np.ndarray, every: int, phase: int, nframes: int):
        if phase == 0:
            # the plugin saves the frames n >= phase with (n - phase) % every == 0 and counts frames from 1: phase 0
            # is the same as phase `every` (SharePhase 0 with ShareEvery 1 = every frame from frame 1)
            phase = every
        if every <= 0 or phase <= 0:
            raise ValueError(f"Invalid sparse share layout every={every} phase={phase}")
        self.rows, self.every, self.first = rows, every, phase - 1
        self.nframes = nframes

    def __len__(self) -> int:
        return self.nframes

    def _row(self, index: int) -> int | None:
        offset = index - self.first
        if index < 0 or offset < 0 or offset % self.every:
            return None
        row = offset // self.every
        return row if row < len(self.rows) else None

    def has(self, index: int) -> bool:
        return self._row(index) is not None

    def frame_indexes(self) -> range:
        last = min(self.nframes, self.first + self.every * len(self.rows))
        return range(self.first, last, self.every)

    def __getitem__(self, index: int) -> np.ndarray:
        row = self._row(int(index))
        if row is None:
            raise KeyError(f"frame index {index} not saved in this sparse share")
        return self.rows[row]


class DedupedFrames:
    """A per-frame block saved once per distinct content: unique blocks + a uint32 index per frame (index 0 =
    frame 1)."""

    def __init__(self, blocks: np.ndarray, indexes: np.ndarray):
        self.blocks, self.indexes = blocks, indexes

    def __len__(self) -> int:
        return len(self.indexes)

    def has(self, index: int) -> bool:
        return 0 <= index < len(self.indexes)

    def block_id(self, index: int) -> int:
        return int(self.indexes[index])

    def __getitem__(self, index: int) -> np.ndarray:
        return self.blocks[self.indexes[int(index)]]


def share_has_frame(share, index: int) -> bool:
    """True if the share (dense array or SparseShareFrames) holds data for frame index `index`."""
    if isinstance(share, (SparseShareFrames, DedupedFrames)):
        return share.has(index)
    return 0 <= index < len(share)


@dataclass
class Session:
    path: Path
    manifest: dict
    frames: list[dict]          # una entry per frame, indice 0 = frame 1
    palettes: np.ndarray        # (P, entries) uint32 ARGB

    @classmethod
    def load(cls, path: str | Path) -> "Session":
        path = Path(path)
        manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        frames = [json.loads(l) for l in (path / "frames.jsonl").read_text(encoding="utf-8").splitlines() if l]
        n = manifest["palette_entries"]
        pal = np.fromfile(path / "palettes.bin", dtype="<u4")
        palettes = pal.reshape(-1, n) if n else np.zeros((0, 0), np.uint32)
        return cls(path, manifest, frames, palettes)

    @property
    def nframes(self) -> int:
        return len(self.frames)

    def region(self, tag: str) -> np.ndarray:
        for r in self.manifest["regions"]:
            if r["tag"] == tag:
                return np.fromfile(self.path / r["file"], dtype=np.uint8)
        raise KeyError(tag)

    def share_frames(self, tag: str):
        """Contenuto della share per frame: array (nframes, size) uint8, indice 0 = frame 1.

        Shares saved only every N frames ("every"/"phase" in the manifest) come back as SparseShareFrames,
        indexed the same way; check share_has_frame() before reading a frame."""
        for s in self.manifest["frame_shares"]:
            if s["tag"] == tag:
                # Memory-mapped, read-only: long sessions are over 1 GB per share, and loading them whole made
                # the machine swap when several sessions were processed in a row.
                path = self.path / s["file"]
                rows = path.stat().st_size // s["size"]
                if "every" in s:
                    data = (
                        np.memmap(path, dtype=np.uint8, mode="r", shape=(rows, s["size"]))
                        if rows else np.zeros((0, s["size"]), np.uint8)
                    )
                    return SparseShareFrames(data, int(s["every"]), int(s.get("phase", 1)), self.nframes)
                n = min(self.nframes, rows)
                if n == 0:
                    return np.zeros((0, s["size"]), np.uint8)
                return np.memmap(path, dtype=np.uint8, mode="r", shape=(n, s["size"]))
        raise KeyError(tag)

    def item_frames(self, tag: str):
        """Per-frame save state item (`frame_items`, e.g. Neo Geo VRAM): dense memmap (nframes, size) uint8,
        SparseShareFrames when saved every N frames, DedupedFrames when saved as unique blocks + index."""
        for item in self.manifest.get("frame_items", []):
            if item["tag"] != tag:
                continue
            path, size = self.path / item["file"], item["size"]
            rows = path.stat().st_size // size
            data = (
                np.memmap(path, dtype=np.uint8, mode="r", shape=(rows, size))
                if rows else np.zeros((0, size), np.uint8)
            )
            if "index_file" in item:
                indexes = np.fromfile(self.path / item["index_file"], dtype="<u4")[: self.nframes]
                if len(indexes) and int(indexes.max()) >= rows:
                    raise ValueError(f"Item {tag}: index refers to block {int(indexes.max())} of {rows}")
                return DedupedFrames(data, indexes)
            if "every" in item:
                return SparseShareFrames(data, int(item["every"]), int(item.get("phase", 1)), self.nframes)
            return data[: self.nframes]
        raise KeyError(f"item {tag}")

    def item_values(self, tag: str) -> np.ndarray:
        """Small per-frame item (1, 2, 4 or 8 bytes) as little-endian integers, one per frame."""
        for item in self.manifest.get("frame_items", []):
            if item["tag"] == tag:
                dtype = {1: "<u1", 2: "<u2", 4: "<u4", 8: "<u8"}[item["size"]]
                return np.fromfile(self.path / item["file"], dtype=dtype)[: self.nframes]
        raise KeyError(f"item {tag}")

    def has_item(self, tag: str) -> bool:
        return any(item["tag"] == tag for item in self.manifest.get("frame_items", []))

    def has_share(self, tag: str) -> bool:
        return any(s["tag"] == tag for s in self.manifest["frame_shares"])

    def sampled_share_frames(self, tag: str) -> tuple[np.ndarray, np.ndarray]:
        """Return frame numbers and sparse share samples, each row corresponding to one MAME frame."""
        for share in self.manifest.get("sampled_frame_shares", []):
            if share["tag"] == tag:
                frames = np.asarray(share["frames"], dtype=np.int64)
                path = self.path / share["file"]
                expected_size = len(frames) * share["size"]
                if path.stat().st_size != expected_size:
                    raise ValueError(
                        f"Expected {expected_size} bytes for sampled share {tag}, "
                        f"got {path.stat().st_size}"
                    )
                if not len(frames):
                    return frames, np.zeros((0, share["size"]), dtype=np.uint8)
                data = np.memmap(
                    path,
                    dtype=np.uint8,
                    mode="r",
                    shape=(len(frames), share["size"]),
                )
                return frames, data
        raise KeyError(f"sampled share {tag}")

    def read_frames(self, tag: str) -> np.ndarray:
        """Per-frame snapshots of a mapped CPU address-space range, as uint8."""
        for r in self.manifest.get("frame_reads", []):
            if r["tag"] == tag:
                path = self.path / r["file"]
                n = min(self.nframes, path.stat().st_size // r["size"])
                if n == 0:
                    return np.zeros((0, r["size"]), np.uint8)
                return np.memmap(path, dtype=np.uint8, mode="r", shape=(n, r["size"]))
        raise KeyError(f"read range {tag}")

    def watch(self, start: int, end: int) -> np.ndarray:
        """Ultimi valori scritti nell'intervallo osservato, per frame: (nframes, end-start+1) uint8."""
        for w in self.manifest.get("watches", []):
            if w["start"] == start and w["end"] == end:
                data = np.fromfile(self.path / w["file"], dtype=np.uint8)
                n = end - start + 1
                return data[: self.nframes * n].reshape(-1, n)
        raise KeyError(f"watch {start:04x}-{end:04x}")

    def screen(self, frame_index: int) -> np.ndarray | None:
        """Screenshot del frame (indice 0-based) come array (H, W) uint32 ARGB, se esiste."""
        shot = self.frames[frame_index].get("shot")
        if not shot:
            return None
        w, h = self.manifest["screen"]["width"], self.manifest["screen"]["height"]
        return np.fromfile(self.path / shot, dtype="<u4").reshape(h, w)
