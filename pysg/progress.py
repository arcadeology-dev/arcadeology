"""Machine-readable progress lines for long pysg commands.

A command prints `@progress <done> <total> <label>` on stdout; the desktop app turns these lines into its progress
bar (elapsed time and estimated end) instead of logging them. From a console they are just readable lines.
"""
from __future__ import annotations

import re
import time

PREFIX = "@progress "
LINE_RE = re.compile(r"^@progress (\d+) (\d+) (.*)$")


def parse_progress(line: str) -> tuple[int, int, str] | None:
    match = LINE_RE.match(line.strip())
    return (int(match.group(1)), int(match.group(2)), match.group(3)) if match else None


class ProgressReporter:
    """Print progress for `total` steps at most once every `interval` seconds (and always at the end)."""

    def __init__(self, total: int, label: str, interval: float = 1.0, clock=time.monotonic, out=print):
        self.total, self.label, self.interval = max(0, int(total)), label, interval
        self.clock, self.out = clock, out
        self.done = 0
        self.last = None

    def advance(self, steps: int = 1) -> None:
        self.done = min(self.total, self.done + steps)
        now = self.clock()
        if self.last is None or now - self.last >= self.interval or self.done >= self.total:
            self.last = now
            self.out(f"{PREFIX}{self.done} {self.total} {self.label}", flush=True)
