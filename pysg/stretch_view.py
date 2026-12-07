"""Dialogs for the dense capture of a stretch of a recorded game and for pointing at the player.

StretchDialog: first and last frame of the stretch, with the recorded game's screenshots nearest to them.
PickDialog: the stretch's screenshots, one at a time; a click on the character gives the frame and the screen
point for `pysg pick-player`.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from .i18n import tr

FPS = 60
SHOT_LAG_FRAMES = 1          # the plugin's screenshot of frame N shows the VRAM read at the end of frame N - 1
PREVIEW_SCALE = 1
PICK_SCALE = 2


def session_screen(session: Path) -> tuple[int, int]:
    try:
        screen = json.loads((session / "manifest.json").read_text(encoding="utf-8")).get("screen") or {}
        return int(screen.get("width", 0)), int(screen.get("height", 0))
    except (OSError, ValueError):
        return 0, 0


def shot_frames(session: Path) -> list[int]:
    """Frame numbers of the session's screenshots (shots/NNNNNN.argb), in order."""
    folder = session / "shots"
    if not folder.is_dir():
        return []
    return sorted(int(path.stem) for path in folder.glob("*.argb") if path.stem.isdigit())


def shot_image(session: Path, frame: int) -> QImage | None:
    width, height = session_screen(session)
    path = session / "shots" / f"{frame:06d}.argb"
    if not width or not height or not path.is_file():
        return None
    pixels = np.fromfile(path, "<u4")
    if pixels.size < width * height:
        return None
    pixels = (pixels[:width * height] | 0xFF000000).astype("<u4")
    return QImage(pixels.tobytes(), width, height, width * 4, QImage.Format.Format_ARGB32).copy()


def nearest_shot(shots: list[int], frame: int) -> int | None:
    return min(shots, key=lambda shot: abs(shot - frame)) if shots else None


def seconds_text(frames: int) -> str:
    seconds = frames // FPS
    return f"{seconds // 60}:{seconds % 60:02d}"


class StretchDialog(QDialog):
    """First and last frame of the stretch to capture densely; `bytes_per_frame` gives the size estimate."""

    def __init__(self, session: Path, frames: int, bytes_per_frame: int, parent=None, first: int = 0,
                 length: int = 1800):
        super().__init__(parent)
        self.setWindowTitle(tr("Capture a stretch"))
        self.session, self.bytes_per_frame = session, bytes_per_frame
        self.shots = shot_frames(session)
        layout = QVBoxLayout(self)
        intro = QLabel(tr(
            "The recorded game is replayed and, between the two frames, the video memory and the work RAM are "
            "saved at every frame: enough for the animations and to point at the player."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.first = QSpinBox()
        self.last = QSpinBox()
        for box in (self.first, self.last):
            box.setRange(1, max(1, frames))
            box.setSuffix(" " + tr("frame"))
            box.setSingleStep(60)
        # default: the end of the recording (the game proper; the start is title, how to play, character select)
        first = first or max(1, frames - length)
        self.first.setValue(first)
        self.last.setValue(min(frames, first + length))
        form.addRow(tr("From:"), self.first)
        form.addRow(tr("To:"), self.last)
        layout.addLayout(form)
        previews = QHBoxLayout()
        self.first_preview, self.last_preview = QLabel(), QLabel()
        for label in (self.first_preview, self.last_preview):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            previews.addWidget(label)
        layout.addLayout(previews)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.setMaximumWidth(760)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        layout.addWidget(buttons)
        self.first.valueChanged.connect(self._update)
        self.last.valueChanged.connect(self._update)
        self._update()

    def _preview(self, label: QLabel, frame: int) -> None:
        shot = nearest_shot(self.shots, frame)
        image = shot_image(self.session, shot) if shot is not None else None
        if image is None:
            label.setText(tr("(no screenshot)"))
            return
        label.setPixmap(QPixmap.fromImage(image).scaled(image.width() * PREVIEW_SCALE, image.height() * PREVIEW_SCALE))
        label.setToolTip(tr("Screenshot of frame {frame}").format(frame=shot))

    def _update(self) -> None:
        first, last = self.first.value(), self.last.value()
        self._preview(self.first_preview, first)
        self._preview(self.last_preview, last)
        length = last - first + 1
        valid = length > 1
        self.ok_button.setEnabled(valid)
        if not valid:
            self.summary.setText(tr("The last frame must come after the first."))
            return
        self.summary.setText(tr("{frames} frames ({time}), about {size} MB").format(
            frames=length, time=seconds_text(length), size=max(1, length * self.bytes_per_frame // 1_000_000)))

    def stretch(self) -> tuple[int, int]:
        return self.first.value(), self.last.value()


class ClickableImage(QLabel):
    clicked = Signal(int, int)          # screen coordinates (unscaled)

    def __init__(self, scale: int):
        super().__init__()
        self.scale = scale
        self.marker: QPoint | None = None
        self.image: QImage | None = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def show_image(self, image: QImage | None) -> None:
        self.image = image
        self._paint()

    def mousePressEvent(self, event) -> None:
        if self.image is None:
            return
        x, y = int(event.position().x()) // self.scale, int(event.position().y()) // self.scale
        if 0 <= x < self.image.width() and 0 <= y < self.image.height():
            self.marker = QPoint(x, y)
            self._paint()
            self.clicked.emit(x, y)

    def _paint(self) -> None:
        if self.image is None:
            self.setText(tr("(no screenshot)"))
            return
        pixmap = QPixmap.fromImage(self.image).scaled(self.image.width() * self.scale, self.image.height() * self.scale)
        if self.marker is not None:
            painter = QPainter(pixmap)
            painter.setPen(QPen(QColor(255, 60, 60), 2))
            x, y = self.marker.x() * self.scale, self.marker.y() * self.scale
            painter.drawLine(x - 12, y, x + 12, y)
            painter.drawLine(x, y - 12, x, y + 12)
            painter.end()
        self.setPixmap(pixmap)


class PickDialog(QDialog):
    """A screenshot of the stretch and a click on the player's character."""

    def __init__(self, session: Path, players: list[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Point at the player"))
        self.session = session
        self.shots = shot_frames(session)
        self.point: tuple[int, int] | None = None
        layout = QVBoxLayout(self)
        intro = QLabel(tr(
            "Choose a screenshot where the character is clearly visible and click on it: the app follows it through "
            "the stretch and finds its position in RAM."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        top = QHBoxLayout()
        self.player = QComboBox()
        for number in players:
            self.player.addItem(tr("Player {number}").format(number=number), number)
        self.player.setVisible(len(players) > 1)
        top.addWidget(self.player)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(0, len(self.shots) - 1))
        self.slider.setValue(len(self.shots) // 2)
        top.addWidget(self.slider, 1)
        self.frame_label = QLabel()
        top.addWidget(self.frame_label)
        layout.addLayout(top)
        self.image = ClickableImage(PICK_SCALE)
        layout.addWidget(self.image)
        self.setMaximumWidth(720)
        self.hint = QLabel(tr("Click on the character."))
        layout.addWidget(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setEnabled(False)
        layout.addWidget(buttons)
        self.slider.valueChanged.connect(self._show)
        self.image.clicked.connect(self._clicked)
        self._show()

    def current_shot(self) -> int | None:
        return self.shots[self.slider.value()] if self.shots else None

    def _show(self) -> None:
        shot = self.current_shot()
        self.point = None
        self.image.marker = None
        self.ok_button.setEnabled(False)
        self.frame_label.setText(tr("frame {frame}").format(frame=shot) if shot is not None else "")
        self.image.show_image(shot_image(self.session, shot) if shot is not None else None)

    def _clicked(self, x: int, y: int) -> None:
        self.point = (x, y)
        self.ok_button.setEnabled(True)
        self.hint.setText(tr("Point {x}, {y}: press OK to search.").format(x=x, y=y))

    def selection(self) -> tuple[int, int, int, int] | None:
        """(frame for pysg pick-player, x, y, player) or None."""
        shot = self.current_shot()
        if shot is None or self.point is None:
            return None
        return shot - SHOT_LAG_FRAMES, self.point[0], self.point[1], int(self.player.currentData() or 1)
