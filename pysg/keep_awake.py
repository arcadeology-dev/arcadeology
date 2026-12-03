"""Keep Windows from idle sleep while a long job runs (captures, tours, extractions).

Uses SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) on the calling thread and restores it at the end.
It does not change the power settings and does NOT stop the lid action of a laptop: closing the lid still does
what Windows is configured to do (usually sleep). No-op outside Windows.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set_state(flags: int) -> int:
    if sys.platform != "win32":
        return 0
    import ctypes

    return int(ctypes.windll.kernel32.SetThreadExecutionState(flags))


@contextmanager
def keep_awake():
    """Inside the block the PC does not go to idle sleep (the screen may still turn off)."""
    previous = _set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    try:
        yield previous != 0 or sys.platform != "win32"
    finally:
        _set_state(ES_CONTINUOUS)
