"""License and responsibility notice shown at the first start (and again when its text changes).

Not a contract of its own: it summarises the license (LICENSE, PolyForm Noncommercial 1.0.0) and what the user is
responsible for (ROMs, extracted material, trademarks), and asks whether the app may check for new versions. The
texts are pysg/texts/notice.<language>.md, kept out of the code so they can be reviewed on their own.

NOTICE_VERSION: raise it whenever the text changes in substance; every user then sees the notice once more.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import i18n
from .i18n import tr

NOTICE_VERSION = 1
TEXTS = Path(__file__).resolve().parent / "texts"
ACCEPTED_KEY = "accepted_notice"        # QSettings: the NOTICE_VERSION the user accepted
CHECK_UPDATES_KEY = "check_updates"     # QSettings: the app may ask GitHub for the latest version (default on)


def notice_text(language: str | None = None) -> str:
    """The notice in the interface language, else in English (the text that prevails)."""
    language = language or i18n.current_language()
    path = TEXTS / f"notice.{language}.md"
    if not path.is_file():
        path = TEXTS / "notice.en.md"
    return path.read_text(encoding="utf-8")


def notice_accepted(settings: QSettings) -> bool:
    try:
        return int(settings.value(ACCEPTED_KEY, 0) or 0) >= NOTICE_VERSION
    except (TypeError, ValueError):
        return False


def updates_enabled(settings: QSettings) -> bool:
    return settings.value(CHECK_UPDATES_KEY, True, type=bool)


class NoticeDialog(QDialog):
    """First start: accept checkbox, update check choice, Continue / Quit. Later (read_only): just Close."""

    def __init__(self, settings: QSettings, parent: QWidget | None = None, *, read_only: bool = False) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle(tr("Arcadeology: license and terms of use"))
        self.resize(720, 640)
        layout = QVBoxLayout(self)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setMarkdown(notice_text())
        layout.addWidget(self.text, 1)
        self.accept_box = QCheckBox(tr("I have read these terms and I accept them"))
        self.updates_box = QCheckBox(tr("Check for new versions (once a day, on GitHub)"))
        self.updates_box.setChecked(updates_enabled(settings))
        buttons = QDialogButtonBox()
        if read_only:
            accepted = QLabel(tr("You accepted these terms."))
            accepted.setObjectName("noticeAccepted")
            layout.addWidget(accepted)
            buttons.addButton(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(self.reject)
            self.continue_button = None
        else:
            layout.addWidget(self.accept_box)
            layout.addWidget(self.updates_box)
            self.continue_button = QPushButton(tr("Continue"))
            self.continue_button.setProperty("primary", True)
            self.continue_button.setEnabled(False)
            quit_button = QPushButton(tr("Quit"))
            buttons.addButton(self.continue_button, QDialogButtonBox.ButtonRole.AcceptRole)
            buttons.addButton(quit_button, QDialogButtonBox.ButtonRole.RejectRole)
            self.accept_box.toggled.connect(self.continue_button.setEnabled)
            buttons.accepted.connect(self.accept)
            buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self) -> None:
        if self.continue_button is not None:
            if not self.accept_box.isChecked():
                return
            self.settings.setValue(ACCEPTED_KEY, NOTICE_VERSION)
            self.settings.setValue(CHECK_UPDATES_KEY, self.updates_box.isChecked())
            self.settings.sync()
        super().accept()


def ensure_notice_accepted(settings: QSettings, parent: QWidget | None = None) -> bool:
    """True when the user accepted the current notice, now or before; False: the app must quit."""
    if notice_accepted(settings):
        return True
    return NoticeDialog(settings, parent).exec() == QDialog.DialogCode.Accepted
