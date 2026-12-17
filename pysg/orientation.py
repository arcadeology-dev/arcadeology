"""Games whose cabinet has a turned monitor (many vertical shooters): video memory holds the picture lying on its side.

MAME says how the monitor is mounted: new captures keep it in the manifest (`screen.orientation`, "rot270"), for the
older ones `mame -listxml` is asked."""
from __future__ import annotations

import functools
import os
import re
import subprocess
from pathlib import Path

import numpy as np

from . import paths

CREATE_NO_WINDOW = 0x08000000


def parse_orientation(text: str) -> int | None:
    """Clockwise degrees of "rot270"; None if it is something else."""
    found = re.fullmatch(r"rot(0|90|180|270)", text or "")
    return int(found[1]) if found else None


def rotation_from_listxml(text: str, machine: str) -> int | None:
    """Clockwise degrees of the first screen of `machine` in the output of `mame -listxml`."""
    start = text.find(f'<machine name="{machine}"')
    if start < 0:
        return None
    found = re.search(r'<display\b[^>]*\brotate="(\d+)"', text[start:text.find("</machine>", start)])
    return int(found[1]) if found else None


def mame_folder() -> Path:
    """The MAME folder of the app's settings (SG_MAME, also for its child processes); else the one beside the program."""
    return Path(os.environ.get("SG_MAME") or paths.INSTALL_DIR.parent / "MAME")


@functools.lru_cache(maxsize=64)
def _machine_rotation(machine: str, mame: Path) -> int | None:
    try:
        done = subprocess.run([str(mame / "mame.exe"), "-listxml", machine], cwd=str(mame), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return rotation_from_listxml(done.stdout, machine)


def session_rotation(manifest: dict, mame: Path) -> int | None:
    """Clockwise degrees to turn the pictures of a session to see them as on the cabinet; None if nobody knows."""
    known = parse_orientation(str((manifest.get("screen") or {}).get("orientation", "")))
    if known is not None:
        return known
    machine = str(manifest.get("machine") or manifest.get("setname"))
    if not (mame / "mame.exe").is_file():
        return None
    return _machine_rotation(machine, mame)


def rotation_of(manifest: dict) -> int:
    """`session_rotation` with the MAME folder of the settings; 0 if nobody knows."""
    return session_rotation(manifest, mame_folder()) or 0


def turn(picture: np.ndarray, degrees: int) -> np.ndarray:
    """`picture` turned clockwise by a multiple of 90 degrees: no pixel changes."""
    return np.rot90(picture, -(degrees // 90))


def turn_box(box: tuple, size: tuple, degrees: int) -> tuple:
    """The place of `box` (x, y, width, height) of a picture of `size` (width, height) once the picture is turned."""
    x, y, w, h = box
    width, height = size
    for _ in range(degrees // 90 % 4):
        x, y, w, h = height - y - h, x, h, w
        width, height = height, width
    return x, y, w, h


def turn_size(size: tuple, degrees: int) -> tuple:
    return (size[1], size[0]) if degrees % 180 else tuple(size)


def unturn_point(x: int, y: int, size: tuple, degrees: int) -> tuple[int, int]:
    """The pixel of the original picture of `size` that is at x, y once it is turned."""
    return turn_box((x, y, 1, 1), turn_size(size, degrees), -degrees % 360)[:2]
