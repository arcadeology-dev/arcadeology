import environment  # noqa: F401  (Italian texts: see tests/environment.py)
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QWidget

from pysg import desktop_notices as dn


class DesktopNoticeTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = QSettings(str(Path(folder.name) / "s.ini"), QSettings.Format.IniFormat)
        self.window = QWidget()
        tray = patch.object(dn, "QSystemTrayIcon")          # never a real notification on the desktop
        self.tray = tray.start()
        self.addCleanup(tray.stop)
        self.tray.isSystemTrayAvailable.return_value = True
        self.foreground = patch.object(dn, "app_in_foreground", return_value=False).start()
        self.addCleanup(patch.stopall)
        self.notices = dn.DesktopNotices(self.window, self.settings)

    def icon(self) -> MagicMock:
        return self.tray.return_value

    def test_a_long_job_in_the_background_is_announced(self):
        self.notices.job_running("Sheets", 5)
        self.tray.assert_not_called()                       # no icon for a short job
        self.notices.job_running("Sheets", 40)
        self.icon().show.assert_called()
        self.assertTrue(self.notices.job_ended("Task completed", "Sheets", 40))
        self.assertEqual(self.icon().showMessage.call_args[0][:2], ("Task completed", "Sheets"))
        self.notices.job_closed()
        self.icon().hide.assert_not_called()                # still there to be clicked
        self.notices._application_state_changed(Qt.ApplicationState.ApplicationActive)
        self.icon().hide.assert_called()

    def test_no_notification_when_it_is_not_useful(self):
        self.assertFalse(self.notices.job_ended("Task completed", "Sheets", 5))
        self.foreground.return_value = True
        self.assertFalse(self.notices.job_ended("Task completed", "Sheets", 40))
        self.foreground.return_value = False
        self.settings.setValue(dn.ENABLED_KEY, False)
        self.assertFalse(self.notices.job_ended("Task failed", "Sheets", 40, failed=True))
        self.tray.assert_not_called()

    def test_a_cancelled_job_takes_the_icon_away(self):
        self.notices.job_running("Sheets", 40)
        self.notices.job_closed()
        self.icon().hide.assert_called()

    def test_a_click_brings_the_window_back(self):
        self.window.setWindowState(Qt.WindowState.WindowMinimized)
        self.notices.open_window()
        self.assertFalse(self.window.windowState() & Qt.WindowState.WindowMinimized)
        self.window.hide()


if __name__ == "__main__":
    unittest.main()
