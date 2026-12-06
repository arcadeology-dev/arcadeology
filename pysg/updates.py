"""Check for new versions: at most once a day, the app asks GitHub for the latest release of Arcadeology.

One anonymous request to the public GitHub API (no account, no data about the user or the use of the app: like any
web request, GitHub sees the IP address). Nothing is downloaded or installed: when a newer version exists the status
bar shows a link to its release page. The user turns the check on or off in the first-start notice or in Settings
(QSettings check_updates, pysg/notice.py).
"""
from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, QSettings, Signal

from . import __version__

REPOSITORY = "arcadeology-dev/arcadeology"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
CHECK_INTERVAL = timedelta(days=1)
LAST_CHECK_KEY = "last_update_check"     # QSettings: ISO time of the last completed check (UTC)
TIMEOUT_SECONDS = 10


def version_tuple(text: str) -> tuple[int, ...] | None:
    """'v0.2.0' / '0.2.0' -> (0, 2, 0); None when it is not a plain version number (e.g. '0.2.0-beta')."""
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def is_newer(latest: str, current: str = __version__) -> bool:
    new, old = version_tuple(latest), version_tuple(current)
    if new is None or old is None:
        return False
    width = max(len(new), len(old))
    return new + (0,) * (width - len(new)) > old + (0,) * (width - len(old))


def check_due(settings: QSettings, now: datetime | None = None) -> bool:
    """The check is on and the last one was at least a day ago (or never)."""
    from .notice import updates_enabled

    if not updates_enabled(settings):
        return False
    now = now or datetime.now(timezone.utc)
    try:
        last = datetime.fromisoformat(str(settings.value(LAST_CHECK_KEY, "") or ""))
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return not (now - CHECK_INTERVAL < last <= now)


def fetch_latest(timeout: float = TIMEOUT_SECONDS) -> dict | None:
    """{'version': '0.2.0', 'url': release page} of the latest published release; None when there is none yet.
    Raises OSError / ValueError when GitHub cannot be reached or answers something unexpected."""
    request = urllib.request.Request(LATEST_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Arcadeology/{__version__}",      # required by the GitHub API; nothing else is sent
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:                              # no release published yet
            return None
        raise
    tag = str(data.get("tag_name") or "")
    return {"version": tag.lstrip("v"), "url": str(data.get("html_url") or RELEASES_PAGE)}


class UpdateChecker(QObject):
    """Runs the request in a background thread; the signals arrive in the GUI thread (queued connections).
    `found`: a newer version exists. The time of a completed check is saved in the GUI thread too."""

    found = Signal(str, str)        # version, release page
    checked = Signal()              # GitHub answered (with or without a newer version)
    finished = Signal()

    def __init__(self, settings: QSettings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._thread: threading.Thread | None = None
        self.checked.connect(self._save_time)

    def start_if_due(self) -> bool:
        if self._thread is not None or not check_due(self.settings):
            return False
        self._thread = threading.Thread(target=self._run, name="update-check", daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        try:
            latest = fetch_latest()
        except (OSError, ValueError):
            latest = None                               # offline or GitHub unreachable: try again at the next start
        else:
            self.checked.emit()
        if latest and is_newer(latest["version"]):
            self.found.emit(latest["version"], latest["url"])
        self.finished.emit()

    def _save_time(self) -> None:
        self.settings.setValue(LAST_CHECK_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
