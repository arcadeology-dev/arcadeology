"""Dialog for the dense capture of a stretch of a recorded game: first and last frame of the stretch, with the
recorded game's screenshots nearest to them."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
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


FAMILY_REFRESH = {"neogeo": 59.185606, "cps2": 59.637405}   # Hz, for sessions captured before "refresh"
TIMECODE_RE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2})\s*$")


def seconds_text(frames: int, rate: float = FPS) -> str:
    seconds = int(frames / rate)
    return f"{seconds // 60}:{seconds % 60:02d}"


def session_refresh(session: Path | None) -> float:
    """The screen's refresh rate (Hz) the session was captured at: from its manifest, or its hardware family."""
    try:
        manifest = json.loads((session / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return float(FPS)
    refresh = (manifest.get("screen") or {}).get("refresh")
    if isinstance(refresh, (int, float)) and refresh > 0:
        return float(refresh)
    family = manifest.get("family")
    if family is None and any(share.get("tag") == ":objram1" for share in manifest.get("frame_shares", [])):
        family = "cps2"                     # CPS-2 sessions captured before the plugin wrote the family
    return FAMILY_REFRESH.get(str(family), float(FPS))


def timecode(frame: int, rate: float) -> str:
    """Frame number (from 1) as a video editor's timecode mm:ss:ff: minutes and seconds of the game, then the
    frame inside that second (0 to 59 at 60 Hz; a second of a 59.19 Hz game sometimes has one frame less)."""
    index = max(0, frame - 1)
    seconds = int(index / rate)
    frames = index - math.ceil(seconds * rate - 1e-9)
    return f"{seconds // 60:02d}:{seconds % 60:02d}:{frames:02d}"


def timecode_frame(text: str, rate: float) -> int | None:
    """The frame number of a timecode mm:ss:ff (or ss:ff); None if it is not one."""
    match = TIMECODE_RE.match(text)
    if not match:
        return None
    minutes, seconds, frames = int(match.group(1) or 0), int(match.group(2)), int(match.group(3))
    if seconds > 59:
        return None
    return math.ceil((minutes * 60 + seconds) * rate - 1e-9) + frames + 1


class TimecodeBox(QSpinBox):
    """Frame number shown and typed as a timecode mm:ss:ff: the arrows move by a second, the mouse wheel by a
    frame; the frame number in the tooltip."""

    def __init__(self, rate: float, parent=None):
        super().__init__(parent)
        self.rate = rate
        self.setKeyboardTracking(False)
        self.valueChanged.connect(lambda value: self.setToolTip(tr("Frame {frame}").format(frame=value)))

    def textFromValue(self, value: int) -> str:
        return timecode(value, self.rate)

    def valueFromText(self, text: str) -> int:
        frame = timecode_frame(text, self.rate)
        return self.value() if frame is None else frame

    def validate(self, text: str, position: int):
        from PySide6.QtGui import QValidator

        if timecode_frame(text, self.rate) is not None:
            return QValidator.State.Acceptable, text, position
        if re.fullmatch(r"[\d:]*", text.strip()):
            return QValidator.State.Intermediate, text, position
        return QValidator.State.Invalid, text, position

    def stepBy(self, steps: int) -> None:
        self.setValue(self.value() + steps * round(self.rate))

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() // 120
        if steps:
            self.setValue(self.value() + steps)
        event.accept()


class RangeSlider(QWidget):
    """Timeline with two handles for the first and the last frame, like the trim of a video editor: the game's
    screenshots as a film strip, the parts outside the stretch dimmed. Drag a handle to move one end, the inside
    of the stretch to move both, click elsewhere to bring the nearest end there."""

    rangeChanged = Signal(int, int)

    HANDLE = 8          # handle width (pixels)
    STRIP = 44          # film strip height
    MARGIN = HANDLE     # room for the handles at the ends
    ACCENT = QColor("#f5c400")

    def __init__(self, session: Path | None = None, shots: list[int] | None = None, parent=None):
        super().__init__(parent)
        self.session, self.shots = session, shots or []
        self.minimum, self.maximum = 1, 2
        self.first, self.last = 1, 2
        self._drag: tuple[str, int, int, int] | None = None     # (what, press x, first, last)
        self._thumbs: dict[int, QPixmap] = {}
        self.setMinimumHeight(self.STRIP + 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip(tr("Drag the yellow handles to choose the first and the last frame, the inside to move "
                           "the whole stretch."))

    def sizeHint(self) -> QSize:
        return QSize(600, self.STRIP + 8)

    def setRange(self, minimum: int, maximum: int) -> None:
        self.minimum, self.maximum = minimum, max(minimum + 1, maximum)
        self.setValues(self.first, self.last)

    def values(self) -> tuple[int, int]:
        return self.first, self.last

    def setValues(self, first: int, last: int, emit: bool = False) -> None:
        first = max(self.minimum, min(first, self.maximum - 1))
        last = max(first + 1, min(last, self.maximum))
        if (first, last) == (self.first, self.last):
            return
        self.first, self.last = first, last
        self.update()
        if emit:
            self.rangeChanged.emit(first, last)

    # geometry
    def _track(self) -> QRect:
        return QRect(self.MARGIN, 4, max(1, self.width() - 2 * self.MARGIN), self.STRIP)

    def _x(self, frame: int) -> int:
        track = self._track()
        return track.left() + round((frame - self.minimum) * track.width() / (self.maximum - self.minimum))

    def _frame(self, x: int) -> int:
        track = self._track()
        return self.minimum + round((x - track.left()) * (self.maximum - self.minimum) / track.width())

    def _thumb(self, shot: int, height: int) -> QPixmap | None:
        if shot not in self._thumbs:
            image = shot_image(self.session, shot) if self.session is not None else None
            self._thumbs[shot] = (QPixmap() if image is None else
                                  QPixmap.fromImage(image.scaledToHeight(height,
                                                                         Qt.TransformationMode.SmoothTransformation)))
        pixmap = self._thumbs[shot]
        return None if pixmap.isNull() else pixmap

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        track = self._track()
        painter.fillRect(track, QColor("#1b1b1f"))
        # film strip: a screenshot every thumbnail width, the one nearest to the frame under it
        aspect = 4 / 3
        thumb_width = max(16, round(track.height() * aspect))
        x = track.left()
        painter.setClipRect(track)
        while x < track.right():
            shot = nearest_shot(self.shots, self._frame(x + thumb_width // 2))
            pixmap = self._thumb(shot, track.height()) if shot is not None else None
            if pixmap is not None:
                painter.drawPixmap(x, track.top(), pixmap)
            x += pixmap.width() if pixmap is not None else thumb_width
        painter.setClipping(False)
        # outside the stretch: dimmed
        left, right = self._x(self.first), self._x(self.last)
        shade = QColor(0, 0, 0, 170)
        painter.fillRect(QRect(track.left(), track.top(), left - track.left(), track.height()), shade)
        painter.fillRect(QRect(right, track.top(), track.right() - right + 1, track.height()), shade)
        # the stretch: a yellow frame with a handle at each end
        pen = QPen(self.ACCENT, 3)
        painter.setPen(pen)
        painter.drawLine(left, track.top() + 1, right, track.top() + 1)
        painter.drawLine(left, track.bottom() - 1, right, track.bottom() - 1)
        for edge, offset in ((left, -self.HANDLE), (right, 0)):
            handle = QRect(edge + offset, track.top() - 2, self.HANDLE, track.height() + 4)
            painter.fillRect(handle, self.ACCENT)
            painter.setPen(QPen(QColor("#5a4600"), 1))
            middle = handle.center().x()
            painter.drawLine(middle, handle.top() + 12, middle, handle.bottom() - 12)
        painter.end()

    # mouse
    def _hit(self, x: int) -> str:
        left, right = self._x(self.first), self._x(self.last)
        if left - self.HANDLE - 2 <= x <= left + 3:
            return "first"
        if right - 3 <= x <= right + self.HANDLE + 2:
            return "last"
        return "both" if left < x < right else ""

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x = round(event.position().x())
        what = self._hit(x)
        if not what:                        # outside: the nearest end jumps there
            frame = self._frame(x)
            what = "first" if abs(frame - self.first) < abs(frame - self.last) else "last"
            if what == "first":
                self.setValues(frame, self.last, emit=True)
            else:
                self.setValues(self.first, frame, emit=True)
        self._drag = (what, x, self.first, self.last)

    def mouseMoveEvent(self, event) -> None:
        x = round(event.position().x())
        if self._drag is None:
            what = self._hit(x)
            self.setCursor(Qt.CursorShape.SizeHorCursor if what in ("first", "last") else
                           Qt.CursorShape.OpenHandCursor if what == "both" else Qt.CursorShape.ArrowCursor)
            return
        what, start, first, last = self._drag
        delta = self._frame(x) - self._frame(start)
        if what == "first":
            self.setValues(min(first + delta, last - 1), last, emit=True)
        elif what == "last":
            self.setValues(first, max(last + delta, first + 1), emit=True)
        else:
            delta = max(self.minimum - first, min(delta, self.maximum - last))
            self.setValues(first + delta, last + delta, emit=True)

    def mouseReleaseEvent(self, _event) -> None:
        self._drag = None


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
        self.rate = session_refresh(session)
        self.first = TimecodeBox(self.rate)
        self.last = TimecodeBox(self.rate)
        for box in (self.first, self.last):
            box.setRange(1, max(1, frames))
        # default: the end of the recording (the game proper; the start is title, how to play, character select)
        first = first or max(1, frames - length)
        self.first.setValue(first)
        self.last.setValue(min(frames, first + length))
        self.timeline = RangeSlider(session, self.shots)
        self.timeline.setRange(1, max(2, frames))
        self.timeline.setValues(self.first.value(), self.last.value())
        layout.addWidget(self.timeline)
        ends = QHBoxLayout()
        ends.addWidget(QLabel(tr("From:")))
        ends.addWidget(self.first)
        ends.addStretch(1)
        ends.addWidget(QLabel(tr("To:")))
        ends.addWidget(self.last)
        layout.addLayout(ends)
        previews = QHBoxLayout()
        self.first_preview, self.last_preview = QLabel(), QLabel()
        for label in (self.first_preview, self.last_preview):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            previews.addWidget(label)
        layout.addLayout(previews)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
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
        self.timeline.rangeChanged.connect(self._timeline_moved)
        self._update()

    def _preview(self, label: QLabel, frame: int) -> None:
        shot = nearest_shot(self.shots, frame)
        image = shot_image(self.session, shot) if shot is not None else None
        if image is None:
            label.setText(tr("(no screenshot)"))
            return
        label.setPixmap(QPixmap.fromImage(image).scaled(image.width() * PREVIEW_SCALE, image.height() * PREVIEW_SCALE))
        label.setToolTip(tr("Screenshot at {time} (frame {frame})").format(time=timecode(shot, self.rate), frame=shot))

    def _timeline_moved(self, first: int, last: int) -> None:
        for box, value in ((self.first, first), (self.last, last)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self._update()

    def _update(self) -> None:
        first, last = self.first.value(), self.last.value()
        self.timeline.setValues(first, last)
        self._preview(self.first_preview, first)
        self._preview(self.last_preview, last)
        length = last - first + 1
        valid = length > 1
        self.ok_button.setEnabled(valid)
        if not valid:
            self.summary.setText(tr("The last frame must come after the first."))
            return
        self.summary.setText(tr("Length {time} ({frames} frames) · about {size} MB · wait about {wait} (the game "
                                "is played again up to the end of the stretch)").format(
            frames=length, time=seconds_text(length, self.rate),
            size=max(1, length * self.bytes_per_frame // 1_000_000),
            wait=seconds_text(int(last / REPLAY_SPEED) + BOOT_FRAMES, self.rate)))

    def stretch(self) -> tuple[int, int]:
        return self.first.value(), self.last.value()
