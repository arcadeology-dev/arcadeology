import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import json
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from pysg import app, notice, updates


class FakeResponse:
    def __init__(self, data: dict) -> None:
        self.body = json.dumps(data).encode("utf-8")

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.settings = QSettings(*app.SETTINGS_SCOPE)
        for key in (notice.CHECK_UPDATES_KEY, updates.LAST_CHECK_KEY):
            self.settings.remove(key)

    tearDown = setUp

    def test_versions(self) -> None:
        self.assertTrue(updates.is_newer("v0.2.0", "0.1.0"))
        self.assertTrue(updates.is_newer("0.10.0", "0.9.3"))
        self.assertTrue(updates.is_newer("1.0", "0.9.9"))
        self.assertFalse(updates.is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(updates.is_newer("0.1", "0.1.0"))
        self.assertFalse(updates.is_newer("0.0.9", "0.1.0"))
        self.assertFalse(updates.is_newer("0.2.0-beta", "0.1.0"))      # not a plain version: ignored

    def test_at_most_once_a_day_and_only_when_allowed(self) -> None:
        now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(updates.check_due(self.settings, now))           # never checked
        self.settings.setValue(updates.LAST_CHECK_KEY, (now - timedelta(hours=3)).isoformat())
        self.assertFalse(updates.check_due(self.settings, now))
        self.settings.setValue(updates.LAST_CHECK_KEY, (now - timedelta(hours=25)).isoformat())
        self.assertTrue(updates.check_due(self.settings, now))
        self.settings.setValue(updates.LAST_CHECK_KEY, (now + timedelta(days=3)).isoformat())   # clock moved back
        self.assertTrue(updates.check_due(self.settings, now))
        self.settings.setValue(notice.CHECK_UPDATES_KEY, False)
        self.assertFalse(updates.check_due(self.settings, now))

    def test_latest_release_from_github(self) -> None:
        data = {"tag_name": "v0.2.0", "html_url": "https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.0"}
        with patch("urllib.request.urlopen", return_value=FakeResponse(data)) as urlopen:
            self.assertEqual(updates.fetch_latest(), {"version": "0.2.0", "url": data["html_url"]})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, updates.LATEST_URL)
        self.assertTrue(request.get_header("User-agent").startswith("Arcadeology/"))

    def test_no_release_yet(self) -> None:
        error = urllib.error.HTTPError(updates.LATEST_URL, 404, "Not Found", {}, None)
        with patch("urllib.request.urlopen", side_effect=error):
            self.assertIsNone(updates.fetch_latest())

    def test_checker_reports_a_newer_version_and_saves_the_time(self) -> None:
        found = []
        checker = updates.UpdateChecker(self.settings)
        checker.found.connect(lambda version, url: found.append((version, url)))
        with patch.object(updates, "fetch_latest", return_value={"version": "9.0.0", "url": "https://example.org/r"}):
            self.assertTrue(checker.start_if_due())
            checker._thread.join(5)
        self.qt_app.processEvents()
        self.assertEqual(found, [("9.0.0", "https://example.org/r")])
        self.assertTrue(str(self.settings.value(updates.LAST_CHECK_KEY, "")))
        self.assertFalse(updates.check_due(self.settings))

    def test_offline_tries_again_later(self) -> None:
        checker = updates.UpdateChecker(self.settings)
        with patch.object(updates, "fetch_latest", side_effect=OSError("offline")):
            checker.start_if_due()
            checker._thread.join(5)
        self.qt_app.processEvents()
        self.assertTrue(updates.check_due(self.settings))

    def test_status_bar_link(self) -> None:
        with patch.object(app.MainWindow, "scan_roms"):
            window = app.MainWindow()
        try:
            self.assertTrue(window.update_label.isHidden())
            window.show_update("0.2.0", "https://example.org/r")
            self.assertFalse(window.update_label.isHidden())
            self.assertIn("Arcadeology 0.2.0 è disponibile", window.update_label.text())
            self.assertIn('href="https://example.org/r"', window.update_label.text())
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
