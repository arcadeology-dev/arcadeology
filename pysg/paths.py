"""Where Arcadeology finds its own files and where it keeps the user's data.

Two folders:

- APP_DIR   the program: pysg, families/, games/ (community profiles), locale/, mame_probe/, mame_plugin/,
            capture.ps1, soundtest.ps1. Replaced as a whole by every new version; never written to.
- DATA_DIR  the user's data: local/ (own profiles and drafts), sessions/, output/, settings.ini (portable build).
            Never part of a release package, so unpacking a new version cannot overwrite it.

From the sources (python app.py) both are the project folder, as before. In the portable build (PyInstaller,
see tools/arcadeology.spec) the layout is:

    Arcadeology/
    ├── Arcadeology.exe        the app
    ├── arcadeology-cli.exe    the engine (pysg commands; the app runs it as a child process)
    ├── app/                   APP_DIR
    └── data/                  DATA_DIR

The environment variable SG_DATA_DIR moves the data folder elsewhere. The folder is published to child processes
(PowerShell scripts, MAME Lua scripts) as SG_DATA_ROOT.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent / "app")).resolve()
    INSTALL_DIR = Path(sys.executable).resolve().parent
    _default_data = INSTALL_DIR / "data"
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    INSTALL_DIR = APP_DIR
    _default_data = APP_DIR

DATA_DIR = Path(os.environ.get("SG_DATA_DIR") or _default_data).resolve()

CLI_EXE = INSTALL_DIR / "arcadeology-cli.exe"
SETTINGS_FILE = DATA_DIR / "settings.ini"

# Child processes (capture.ps1, soundtest.ps1, MAME Lua scripts) read local/ and write sessions/ under this folder.
os.environ.setdefault("SG_DATA_ROOT", str(DATA_DIR))


def ensure_data_dir() -> None:
    """Create the data folder and its sub-folders (portable build: first start)."""
    for name in ("local", "sessions", "output"):
        (DATA_DIR / name).mkdir(parents=True, exist_ok=True)
