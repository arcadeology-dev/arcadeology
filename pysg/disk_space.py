"""Disk space: an estimate before a capture starts and a watch while it writes.

Captures write a lot (a Metal Slug tour with the VRAM every 5 frames ~1.4 GB, a dense move probe ~70 KB per frame,
a sound test ~1.6 GB of raw WAV). Before a job the app compares the estimate with the free space; while the job
runs a watch stops it when the free space falls below MIN_FREE_BYTES: a capture is asked to stop cleanly (the
plugin sees <session>/stop_request and exits as at the end, so the manifest is written and the partial session can
be used), anything else is ended.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from threading import Event, Thread
from typing import Callable

from .i18n import tr

GIB = 1024 ** 3
MIN_FREE_BYTES = 2 * GIB          # always left free: the system and other programs need room too
STOP_REQUEST = "stop_request"     # file the capture plugin looks for in the session folder
WATCH_SECONDS = 2.0
STOP_GRACE_SECONDS = 30.0         # after a stop request, time for MAME to exit by itself before it is ended

# Bytes written per captured frame, measured on real sessions; per graphics pipeline, for the share saved at every
# `share_every` frames plus what is saved at every frame (palettes, reads, frame index).
NEOGEO_VRAM_BYTES = 70_000        # VRAM of one frame
MEGADRIVE_VRAM_BYTES = 66_000     # VRAM of one frame (64 KB + CRAM, VSRAM, registers)
CPS2_OBJECT_RAM_BYTES = 16_384    # both object RAM banks
CPS1_SPRITE_LIST_BYTES = 2_048    # the buffered sprite list
CPS2_GFXRAM_BYTES = 196_608       # one :gfxram sample (capture_sampling.every)
PER_FRAME_BYTES = 1_000
OTHER_FRAME_BYTES = 8_000         # single-board games (gng, bublbobl, 88games): small shares at every frame
SCREENSHOT_BYTES = 320 * 224 * 4
AUDIO_BYTES_PER_SECOND = 48_000 * 2 * 2      # raw sound test recording: 48 kHz, stereo, 16 bit
TOUR_FRAMES = 150_000             # an automatic tour: about 1.5 times the longest seen (Metal Slug ~94,000)
RECORDING_FRAMES = 60_000         # a recorded game, replayed and captured: ~17 minutes of play
AUDIO_DEFAULT_BYTES = 3 * GIB     # sound test without a track list yet (made by the automatic setup)


def available_memory() -> int | None:
    """Physical memory free now (bytes), None where it cannot be read (outside Windows)."""
    import sys

    if sys.platform != "win32":
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("available", ctypes.c_ulonglong), ("total_page", ctypes.c_ulonglong),
                    ("available_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong),
                    ("available_virtual", ctypes.c_ulonglong), ("available_extended", ctypes.c_ulonglong)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.available)


def free_bytes(path: Path) -> int:
    """Free bytes on the drive of `path` (the nearest folder that exists)."""
    path = Path(path).resolve()
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free


def size_text(size: float) -> str:
    return f"{size / GIB:.1f} GB" if size >= GIB / 10 else f"{size / 1024 ** 2:.0f} MB"


def capture_bytes(profile: dict | None, frames: int, share_every: int | None = None, shot_every: int = 300) -> int:
    """Estimated size of a capture of `frames` frames with the profile's sampling (share_every overrides it)."""
    profile = profile or {}
    sampling = profile.get("capture_sampling") or {}
    every = max(1, int(share_every or sampling.get("share_every") or 1))
    graphics = profile.get("graphics")
    if graphics == "neogeo":
        per_frame = NEOGEO_VRAM_BYTES / every + PER_FRAME_BYTES
    elif graphics == "megadrive":
        per_frame = MEGADRIVE_VRAM_BYTES / every + PER_FRAME_BYTES
    elif graphics in ("cps2", "cps1"):
        objects = CPS1_SPRITE_LIST_BYTES if graphics == "cps1" else CPS2_OBJECT_RAM_BYTES
        per_frame = (objects / every + CPS2_GFXRAM_BYTES / max(1, int(sampling.get("every") or 60))
                     + PER_FRAME_BYTES)
    else:
        per_frame = OTHER_FRAME_BYTES
    shots = frames // shot_every * SCREENSHOT_BYTES if shot_every else 0
    return int(frames * per_frame + shots)


def audio_bytes(seconds: float) -> int:
    """Raw sound test recording of `seconds` plus the processed WAVs (at most about half of it)."""
    return int(seconds * AUDIO_BYTES_PER_SECOND * 1.5)


def track_seconds(track_file: Path) -> float:
    """Longest recording time of a tracks.txt (code|file|seconds lines)."""
    total = 0.0
    for line in Path(track_file).read_text(encoding="utf-8").splitlines():
        fields = line.split("|")
        if len(fields) >= 3:
            try:
                total += float(fields[2])
            except ValueError:
                pass
    return total


def shortage(path: Path, needed: int, free: int | None = None) -> str | None:
    """None if `needed` bytes fit on the drive of `path` leaving MIN_FREE_BYTES free; else the message."""
    free = free_bytes(path) if free is None else free
    if free - needed >= MIN_FREE_BYTES:
        return None
    return tr("Not enough disk space on {drive}: free {free}, this job needs about {needed} and {reserve} must stay "
              "free.").format(drive=Path(path).resolve().anchor or Path(path), free=size_text(free),
                              needed=size_text(needed), reserve=size_text(MIN_FREE_BYTES))


class DiskWatch:
    """While running, checks the free space of `path` every WATCH_SECONDS; below MIN_FREE_BYTES it calls `stop`
    once (and `triggered` becomes true)."""

    def __init__(self, path: Path, stop: Callable[[], None], minimum: int = MIN_FREE_BYTES,
                 interval: float = WATCH_SECONDS, free: Callable[[Path], int] = free_bytes):
        self.path, self.stop, self.minimum, self.interval, self.free = Path(path), stop, minimum, interval, free
        self.triggered = False
        self._done = Event()
        self._thread = Thread(target=self._run, name="disk-watch", daemon=True)

    def _run(self) -> None:
        while not self._done.wait(self.interval):
            try:
                low = self.free(self.path) < self.minimum
            except OSError:
                continue
            if low:
                self.triggered = True
                self.stop()
                return

    def __enter__(self) -> "DiskWatch":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        self._thread.join()

    def message(self) -> str:
        return tr("Stopped: less than {reserve} free on the disk of {path}. Free some space and start again.").format(
            reserve=size_text(self.minimum), path=self.path)


def request_stop(session: Path) -> None:
    """Ask a running capture to stop cleanly (the plugin exits within 60 frames)."""
    session.mkdir(parents=True, exist_ok=True)
    (session / STOP_REQUEST).write_text("disk space\n", encoding="utf-8")
