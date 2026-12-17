"""Windows notifications about the running job, for when the app's window is not in the foreground: a long job has
ended, has failed, or needs something from the user (the laptop went on battery).

Qt shows a notification through an icon near the clock: the icon is there only while a long job runs and until the
user comes back to the app. Nothing is shown for short jobs or while the user is looking at the app."""
from __future__ import annotations

from PySide6.QtCore import QObject, QSettings, Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

from .activity_bar import app_icon

ENABLED_KEY = "notifications"       # QSettings, default on
LONG_JOB_SECONDS = 30
SHOWN_MS = 10_000                   # Windows applies its own duration


def notifications_enabled(settings: QSettings) -> bool:
    return settings.value(ENABLED_KEY, True, type=bool)


def app_in_foreground() -> bool:
    """One of the app's windows or dialogs has the focus."""
    return QApplication.activeWindow() is not None


class DesktopNotices(QObject):
    def __init__(self, window: QWidget, settings: QSettings) -> None:
        super().__init__(window)
        self.window, self.settings = window, settings
        self.icon: QSystemTrayIcon | None = None
        self.running = False
        QApplication.instance().applicationStateChanged.connect(self._application_state_changed)

    # ------------------------------------------------------------------------------------------- the running job
    def job_running(self, title: str, seconds: float) -> None:
        """Called while a job runs: a long one gets the icon near the clock."""
        self.running = True
        if seconds >= LONG_JOB_SECONDS and notifications_enabled(self.settings):
            self._show_icon(title)

    def job_ended(self, heading: str, text: str, seconds: float, failed: bool = False) -> bool:
        self.running = False
        if seconds < LONG_JOB_SECONDS:
            return False
        return self.notify(heading, text, failed)

    def job_closed(self) -> None:
        """The job is over, however it ended: without a notification to click the icon goes."""
        self.running = False
        if app_in_foreground() or not self._notified:
            self.hide()

    # -------------------------------------------------------------------------------------------- notifications
    _notified = False

    def notify(self, heading: str, text: str, warning: bool = False) -> bool:
        """Shows a notification unless the user is in the app or does not want any; True if shown."""
        if app_in_foreground() or not notifications_enabled(self.settings) or not self._show_icon(text):
            return False
        kind = QSystemTrayIcon.MessageIcon.Warning if warning else app_icon()
        self.icon.showMessage(heading, text, kind, SHOWN_MS)
        self._notified = True
        return True

    def _show_icon(self, text: str) -> bool:
        if self.icon is None:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return False
            self.icon = QSystemTrayIcon(app_icon(), self)
            self.icon.messageClicked.connect(self.open_window)
            self.icon.activated.connect(lambda *_: self.open_window())
        self.icon.setToolTip(f"Arcadeology\n{text}"[:120])      # Windows keeps 127 characters
        self.icon.show()
        return True

    def hide(self) -> None:
        self._notified = False
        if self.icon is not None:
            self.icon.hide()

    def open_window(self) -> None:
        self.window.setWindowState(self.window.windowState() & ~Qt.WindowState.WindowMinimized)
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _application_state_changed(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive and not self.running:
            self.hide()
