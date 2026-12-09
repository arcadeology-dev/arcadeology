"""Dialog for the dense capture of a stretch of a recorded game: first and last frame of the stretch, with the
recorded game's screenshots nearest to them."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout,
)

from .i18n import tr

FPS = 60
PREVIEW_SCALE = 1


def session_screen(session: Path) -> tuple[int, int]:
    try:
        screen = json.loads((session / "manifest.json").read_text(encoding="utf-8")).get("screen") or {}
        return int(screen.get("width", 0)), int(screen.get("height", 0))
    except (OSError, ValueError):
        return 0, 0


def shot_frames(session: Path) -> list[int]:
    """Frame numbers of the session's screenshots (shots/NNNNNN.argb, or .png in a packed session), in order."""
    folder = session / "shots"
    if not folder.is_dir():
        return []
    return sorted({int(path.stem) for pattern in ("*.argb", "*.png") for path in folder.glob(pattern)
                   if path.stem.isdigit()})


def shot_image(session: Path, frame: int) -> QImage | None:
    """A screenshot as an opaque QImage (raw .argb, or the .png of a packed session); None if missing."""
    png = session / "shots" / f"{frame:06d}.png"
    if png.is_file():
        image = QImage(str(png))
        return None if image.isNull() else image.convertToFormat(QImage.Format.Format_RGB32)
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


REPLAY_SPEED = 7          # a game played again headless runs about 7 times faster than real time (mslug, 2026-12)
BOOT_FRAMES = 600         # MAME start and the work after the capture, in frames of waiting


def seconds_text(frames: int) -> str:
    seconds = frames // FPS
    return f"{seconds // 60}:{seconds % 60:02d}"


class StretchDialog(QDialog):
    """First and last frame of the stretch to capture densely; `bytes_per_frame` gives the size estimate."""

    def __init__(self, session: Path, frames: int, bytes_per_frame: int, parent=None, first: int = 0,
                 length: int = 1800):
        super().__init__(parent)
        self.setWindowTitle(tr("Extract animations"))
        self.session, self.bytes_per_frame = session, bytes_per_frame
        self.shots = shot_frames(session)
        layout = QVBoxLayout(self)
        intro = QLabel(tr(
            "Choose the stretch of the game to take the animations from: a few seconds up to a few minutes, where "
            "the characters and enemies you want are on screen (the screenshots below show the first and the last "
            "frame). The game is played again from the start and, inside the stretch, every frame is saved; then "
            "the animations found appear in the Animations tab, where you can also make your own."))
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
        self.ok_button.setText(tr("Extract"))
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
        self.summary.setText(tr("{frames} frames ({time}), about {size} MB; wait about {wait} (the game is played "
                                "again up to the end of the stretch)").format(
            frames=length, time=seconds_text(length), size=max(1, length * self.bytes_per_frame // 1_000_000),
            wait=seconds_text(int(last / REPLAY_SPEED) + BOOT_FRAMES)))

    def stretch(self) -> tuple[int, int]:
        return self.first.value(), self.last.value()
