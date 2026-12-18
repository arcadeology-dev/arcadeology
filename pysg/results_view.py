"""Result browsers for the desktop app: extracted audio with a player, published sprite/tile sheets with a viewer."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl, Signal

from .i18n import N_, tr
from .tree_clicks import open_on_click
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStyle,
    QStyleOptionSlider,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

AUDIO_TYPES = {
    "loop": N_("loop"),
    "ends": N_("ends"),
    "sfx": N_("effect"),
}


class SeekSlider(QSlider):
    """Playback position: a click on the bar jumps there (a plain QSlider moved by one page step, 10 ms of a track
    measured in milliseconds: nothing seemed to happen), the handle can then be dragged, and `seek` is emitted once,
    when the mouse is released, instead of moving the player at every pixel of the drag."""

    seek = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.sliderReleased.connect(lambda: self.seek.emit(self.value()))

    def value_at(self, x: float) -> int:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                      QStyle.SubControl.SC_SliderGroove, self)
        handle = style.subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                      QStyle.SubControl.SC_SliderHandle, self)
        span = max(1, groove.width() - handle.width())
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                              int(x - groove.x() - handle.width() / 2), span)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            self.setSliderPosition(self.value_at(event.position().x()))   # the handle comes under the mouse
        super().mousePressEvent(event)                                       # and the drag starts from there

    def keyReleaseEvent(self, event) -> None:
        super().keyReleaseEvent(event)
        if not self.isSliderDown():
            self.seek.emit(self.value())


def format_time(milliseconds: int) -> str:
    seconds = max(0, int(milliseconds // 1000))
    return f"{seconds // 60}:{seconds % 60:02d}"


def audio_entries(audio_dir: Path) -> list[dict]:
    """WAV files of a game's audio folder with type and duration from audio_report.json (if present)."""
    if not audio_dir.is_dir():
        return []
    report = {}
    report_path = audio_dir / "audio_report.json"
    if report_path.is_file():
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            report = data.get("tracks", {}) if isinstance(data, dict) else {}
        except (OSError, ValueError):
            report = {}
    entries = []
    for path in sorted(audio_dir.glob("*.wav")):
        info = report.get(path.name, {}) if isinstance(report, dict) else {}
        kind = str(info.get("type", ""))
        label = tr(AUDIO_TYPES[kind]) if kind in AUDIO_TYPES else (tr("no loop") if kind.startswith("no loop") else kind)
        entries.append({
            "path": path,
            "name": path.stem,
            "type": label,
            "duration_s": info.get("duration_s"),
            "loop_s": info.get("loop_s"),
        })
    return entries


TRACK_NAME_RE = re.compile(r"^(music|sfx)_(?:\d_[a-z_]+?_)?(\d{3})(?:_x\d+)?(?:_(.*))?$")


def track_title(stem: str) -> str:
    """Descriptive part of a track name, as the user would type it: "music_033_Main_Theme" -> "Main Theme";
    "sfx_2_medium_160" (listening group, no title yet) -> ""."""
    match = TRACK_NAME_RE.match(stem)
    return (match.group(3) or "").replace("_", " ") if match else stem.replace("_", " ")


def renamed_track(stem: str, title: str) -> str:
    """New WAV file name for a track: the type prefix (music_/sfx_, it decides the processing) and the sound code
    stay, the title is reduced to safe ASCII (MAME's Lua writes the file names)."""
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    if not text:
        raise ValueError(tr("the name must contain at least one letter or digit"))
    match = TRACK_NAME_RE.match(stem)
    if match:
        return f"{match.group(1)}_{match.group(2)}_{text}.wav"
    prefix = "sfx" if stem.startswith("sfx") else "music"
    return f"{prefix}_{text}.wav"


def rename_track(audio_dir: Path, old_name: str, title: str, tracks_file: Path | None = None) -> Path:
    """Rename an extracted track: the WAV, its audio_report.json entry and, if given, its line in the sound test track
    list (tracks.txt of the game folder, local/<set>/ or games/<set>/), so the next extraction writes the same name. Returns the new WAV path."""
    old_path = audio_dir / old_name
    new_name = renamed_track(old_path.stem, title)
    new_path = audio_dir / new_name
    if new_name == old_name:
        return old_path
    if not old_path.is_file():
        raise FileNotFoundError(tr("track not found: {path}").format(path=old_path))
    if new_path.exists():
        raise FileExistsError(tr("a track named {name} already exists").format(name=new_name))
    report_path = audio_dir / "audio_report.json"
    report = None
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        tracks = report.get("tracks", {}) if isinstance(report, dict) else {}
        if old_name in tracks:
            tracks[new_name] = tracks.pop(old_name)
    lines = None
    if tracks_file is not None and tracks_file.is_file():
        lines = tracks_file.read_text(encoding="ascii").splitlines()
        for index, line in enumerate(lines):
            fields = line.split("|")
            if len(fields) >= 2 and fields[1].strip() == old_name:
                fields[1] = new_name
                lines[index] = "|".join(fields)
    old_path.rename(new_path)
    if report is not None:
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if lines is not None:
        tracks_file.write_text("\n".join(lines) + "\n", encoding="ascii")
    return new_path


GRID_RGB = (80, 80, 110)     # layout.GRID: the 1-pixel cell lines drawn into every sheet


def _removable_lines(grid: np.ndarray, empty: np.ndarray, axis: int) -> np.ndarray:
    """Lines (columns for axis=0, rows for axis=1) of a regular grid: grid pixels on at least half of the lines that
    contain grid at all, plus the transparent separator next to them (cells are drawn 1 pixel apart)."""
    band = grid.any(axis=1 - axis)                          # rows (or columns) crossed by the grid
    span = max(1, int(band.sum()))
    counts = grid[band].sum(axis=0) if axis == 0 else grid[:, band].sum(axis=1)
    lines = counts >= span / 2
    clean = ((grid | empty)[band].all(axis=0) if axis == 0 else (grid | empty)[:, band].all(axis=1))
    neighbours = np.zeros_like(lines)
    neighbours[1:] |= lines[:-1]
    neighbours[:-1] |= lines[1:]
    return lines | (clean & neighbours)


def hide_grid(rgba: np.ndarray) -> np.ndarray:
    """Sheet without its grid: lines of a regular grid (equal-size cells, as in the scenery sheets) are removed
    with their 1-pixel gaps, so adjacent cells join seamlessly; the other grid pixels (cell frames of different
    sizes in the object sheets) become transparent."""
    rgba = np.asarray(rgba, dtype=np.uint8)
    grid = (rgba[..., 0] == GRID_RGB[0]) & (rgba[..., 1] == GRID_RGB[1]) & (rgba[..., 2] == GRID_RGB[2]) \
        & (rgba[..., 3] == 255)
    if not grid.any():
        return rgba
    # the legend and the panel title above the first grid line stay untouched (removing grid columns over the
    # whole height cut letters out of the text)
    top = int(np.argmax(grid.any(axis=1)))
    body, body_grid = rgba[top:], grid[top:]
    empty = body[..., 3] == 0
    keep_columns = ~_removable_lines(body_grid, empty, 0)
    keep_rows = ~_removable_lines(body_grid, empty, 1)
    cleaned = body[keep_rows][:, keep_columns].copy()
    cleaned[body_grid[keep_rows][:, keep_columns]] = 0
    width = max(rgba.shape[1], cleaned.shape[1])
    result = np.zeros((top + cleaned.shape[0], width, 4), np.uint8)
    result[:top, :rgba.shape[1]] = rgba[:top]
    result[top:, :cleaned.shape[1]] = cleaned
    return result


def sheet_entries(sprites_dir: Path) -> list[Path]:
    """Published sheets (PNG) of a game, work folder excluded, ordered by folder then name."""
    if not sprites_dir.is_dir():
        return []
    sheets = [
        path for path in sprites_dir.rglob("*.png")
        if "work" not in path.relative_to(sprites_dir).parts
    ]

    def order(path: Path):
        relative = path.relative_to(sprites_dir)
        name = path.stem.lower()
        # in each folder: sprite sheets first, then backgrounds/tiles, then the rest
        kind = 0 if name.startswith("sheet_sprites") else 1 if name.startswith(("sheet_scroll", "sheet_tiles", "sheet_chars")) else 2
        return len(relative.parts), str(relative.parent).lower(), kind, name

    return sorted(sheets, key=order)


FONTS_FOLDER = "fonts"


def font_entries(sprites_dir: Path) -> list[Path]:
    """Fonts of the text layer (pysg fonts), published next to the sprites: <set>\\fonts. Previews first, then the
    pictures of the characters and the sheet of the whole layer."""
    folder = sprites_dir.parent / FONTS_FOLDER
    if not folder.is_dir():
        return []

    def order(path: Path):
        name = path.stem.lower()
        return (0 if name.endswith("_preview") else 2 if name.startswith("sheet_") else 1), name

    return sorted(folder.glob("*.png"), key=order)


class AudioPanel(QWidget):
    """List of extracted tracks and a simple player."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(0.6)
        self.current_path: Path | None = None
        self.audio_dir: Path | None = None
        self.tracks_file: Path | None = None    # the game's tracks.txt: renames are written there too

        layout = QVBoxLayout(self)
        self.info = QLabel(tr("Select a game."))
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.tracks = QListWidget()
        # one click on a track plays it (the first row selected when the list loads does not start by itself)
        self.tracks.itemClicked.connect(lambda _item: self.play_selected())
        self.tracks.currentItemChanged.connect(lambda *_: self._update_buttons())
        layout.addWidget(self.tracks, 1)

        controls = QHBoxLayout()
        self.play_button = QPushButton(tr("Play"))
        self.play_button.clicked.connect(self.toggle_play)
        self.stop_button = QPushButton(tr("Stop"))
        self.stop_button.clicked.connect(self.player.stop)
        self.position = SeekSlider()
        self.position.seek.connect(self.player.setPosition)
        self.position.sliderMoved.connect(self._show_time)
        self.time_label = QLabel("0:00 / 0:00")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(60)
        self.volume.setMaximumWidth(110)
        self.volume.setToolTip(tr("Volume"))
        self.volume.valueChanged.connect(lambda value: self.audio_output.setVolume(value / 100))
        self.rename_button = QPushButton(tr("Rename…"))
        self.rename_button.setToolTip(
            tr("Names the selected track (kept in the next extractions too); also with a double click")
        )
        self.rename_button.clicked.connect(self.rename_selected)
        self.tracks.itemDoubleClicked.connect(lambda _item: self.rename_selected())
        controls.addWidget(self.play_button)
        controls.addWidget(self.stop_button)
        controls.addWidget(self.rename_button)
        controls.addWidget(self.position, 1)
        controls.addWidget(self.time_label)
        controls.addWidget(QLabel(tr("Volume")))
        controls.addWidget(self.volume)
        layout.addLayout(controls)

        output_row = QHBoxLayout()
        output_row.addWidget(QLabel(tr("Audio output")))
        self.device = QComboBox()
        self.device.setToolTip(tr("Device the tracks play on (default: the Windows one)"))
        self.device.currentIndexChanged.connect(self._device_changed)
        output_row.addWidget(self.device, 1)
        layout.addLayout(output_row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        from PySide6.QtMultimedia import QMediaDevices

        self.media_devices = QMediaDevices(self)
        self.media_devices.audioOutputsChanged.connect(self._fill_devices)
        self._fill_devices()

        self.player.durationChanged.connect(lambda duration: self.position.setRange(0, duration))
        self.player.positionChanged.connect(self._position_changed)
        self.player.playbackStateChanged.connect(lambda *_: self._update_buttons())
        self.player.errorOccurred.connect(self._error)
        self.current_path: Path | None = None
        self._update_buttons()

    def _fill_devices(self) -> None:
        from PySide6.QtMultimedia import QMediaDevices

        current = self.audio_output.device()
        default = QMediaDevices.defaultAudioOutput()
        self.device.blockSignals(True)
        self.device.clear()
        for device in QMediaDevices.audioOutputs():
            label = device.description() + (" (" + tr("Windows default") + ")" if device.id() == default.id() else "")
            self.device.addItem(label, device)
        ids = [self.device.itemData(index).id() for index in range(self.device.count())]
        wanted = current.id() if not current.isNull() and current.id() in ids else default.id()
        self.device.setCurrentIndex(ids.index(wanted) if wanted in ids else 0)
        self.device.blockSignals(False)
        self._device_changed()

    def _device_changed(self, *_args) -> None:
        device = self.device.currentData()
        if device is not None:
            self.audio_output.setDevice(device)
        self._update_status()

    def _error(self, _error, message: str) -> None:
        self.status.setText(tr("Playback error: {message}").format(
            message=message or tr("unsupported format or unreadable file")))
        self._error_shown = True

    def load(self, audio_dir: Path | None, tracks_file: Path | None = None, select: Path | None = None) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        self.current_path = None
        self.audio_dir = audio_dir
        self.tracks_file = tracks_file
        self.tracks.clear()
        entries = audio_entries(audio_dir) if audio_dir else []
        if not entries:
            self.info.setText(tr("No audio extracted for this game (use \"{button}\").").format(button=tr("Extract audio")))
        else:
            total = sum(entry["duration_s"] or 0 for entry in entries)
            self.info.setText(tr("{n} tracks in {folder} · total length {time}").format(
                n=len(entries), folder=audio_dir, time=format_time(int(total * 1000))))
        for entry in entries:
            details = [entry["type"]] if entry["type"] else []
            if entry["duration_s"]:
                details.append(format_time(int(entry["duration_s"] * 1000)))
            item = QListWidgetItem(f"{entry['name']}  ·  {' · '.join(details)}" if details else entry["name"])
            item.setData(Qt.ItemDataRole.UserRole, str(entry["path"]))
            if entry["loop_s"]:
                item.setToolTip(tr("Loop of {seconds} s found (intro + 2 loops + fade-out)").format(seconds=entry['loop_s']))
            self.tracks.addItem(item)
        if self.tracks.count():
            paths = [self.tracks.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.tracks.count())]
            self.tracks.setCurrentRow(paths.index(str(select)) if select and str(select) in paths else 0)
        self._update_buttons()

    def rename_selected(self, title: str | None = None) -> Path | None:
        """Ask a new title for the selected track (or use `title`) and rename it; returns the new path."""
        from PySide6.QtWidgets import QInputDialog, QMessageBox

        item = self.tracks.currentItem()
        if item is None or self.audio_dir is None:
            return None
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        if title is None:
            title, accepted = QInputDialog.getText(
                self,
                tr("Rename track"),
                tr("Name for {file}\n(type and code stay: {prefix})").format(
                    file=path.name, prefix=renamed_track(path.stem, 'Name').replace('Name.wav', '…')),
                text=track_title(path.stem),
            )
            if not accepted:
                return None
        self.player.stop()
        self.player.setSource(QUrl())       # release the file before renaming it
        self.current_path = None
        try:
            new_path = rename_track(self.audio_dir, path.name, title, self.tracks_file)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Rename track"), tr("Cannot rename: {error}").format(error=exc))
            return None
        self.load(self.audio_dir, self.tracks_file, select=new_path)
        self.status.setText(tr("Renamed to {name}").format(name=new_path.name))
        return new_path

    def play_selected(self) -> None:
        item = self.tracks.currentItem()
        if item is None:
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        if path != self.current_path:
            self.status.setText("")   # clear an earlier error
            self._error_shown = False
            self.player.setSource(QUrl.fromLocalFile(str(path)))
            self.current_path = path
        self.player.play()

    def toggle_play(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer

        item = self.tracks.currentItem()
        same_track = item is not None and Path(item.data(Qt.ItemDataRole.UserRole)) == self.current_path
        if same_track and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.play_selected()

    def _position_changed(self, position: int) -> None:
        if self.position.isSliderDown():
            return                               # while dragging, the handle and the time follow the mouse
        self.position.setValue(position)
        self._show_time(position)

    def _show_time(self, position: int) -> None:
        self.time_label.setText(f"{format_time(position)} / {format_time(self.player.duration())}")

    def _update_buttons(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer

        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        item = self.tracks.currentItem()
        same_track = item is not None and Path(item.data(Qt.ItemDataRole.UserRole)) == self.current_path
        self.play_button.setText(tr("Pause") if playing and same_track else tr("Play"))
        self.play_button.setEnabled(item is not None)
        self.rename_button.setEnabled(item is not None)
        self.stop_button.setEnabled(self.current_path is not None)
        self._update_status()

    def _update_status(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer

        if not hasattr(self, "status") or getattr(self, "_error_shown", False):
            return
        state = self.player.playbackState()
        device = self.audio_output.device().description() or tr("default device")
        if self.current_path is None or state == QMediaPlayer.PlaybackState.StoppedState:
            self.status.setText(tr("Output: {device}").format(device=device))
        else:
            text = (tr("Playing: {track} · output: {device}") if state == QMediaPlayer.PlaybackState.PlayingState
                    else tr("Paused: {track} · output: {device}"))
            self.status.setText(text.format(track=self.current_path.stem, device=device))


class SheetImage(QLabel):
    """The shown sheet; `clicked` gives the place of a left click and the keys held, `frame` outlines the chosen
    sprite, `others` (rectangles) the other ones of a multiple choice."""

    clicked = Signal(QPoint, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.frame = QFrame(self)
        self.frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.frame.setStyleSheet("border: 3px solid #2ec4b6; background: rgba(46, 196, 182, 45);")
        self.frame.hide()
        self.others: list[QRect] = []

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.others:
            painter = QPainter(self)
            painter.setPen(QPen(QColor("#2ec4b6"), 3))
            painter.setBrush(QColor(46, 196, 182, 45))
            for box in self.others:
                if box.intersects(event.rect()):
                    painter.drawRect(box.adjusted(1, 1, -2, -2))
            painter.end()

    def mouseReleaseEvent(self, event) -> None:
        position = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(position):
            self.clicked.emit(position, event.modifiers())
        super().mouseReleaseEvent(event)


# reports of the families whose sprites can be corrected
CORRECTABLE_REPORTS = ("cps1_report.json", "cps2_report.json", "neogeo_report.json", "megadrive_report.json")


class FixMenu(QMenu):
    """Menu of the chosen sprites: the Delete key discards them here too (an open menu takes all the keys)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.discard: QAction | None = None

    def add_discard(self, text: str, discard) -> None:
        self.discard = self.addAction(text, discard)
        self.discard.setShortcut(QKeySequence(Qt.Key.Key_Delete))       # written beside the text
        self.discard.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.discard.setShortcutVisibleInContextMenu(True)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete and self.discard is not None:
            action = self.discard
            self.discard = None
            action.trigger()
            self.close()
            return
        super().keyPressEvent(event)


class SpritePanel(QWidget):
    """Published sheets grouped by folder, with a zoomable viewer."""

    regenerate_requested = Signal()     # make the sheets again, with the corrections of the user

    ZOOMS = {"100%": 1.0, "200%": 2.0, "50%": 0.5, N_("Fit to width"): None}   # first = default

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.info = QLabel(tr("Select a game."))
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.sheets = QTreeWidget()
        self.sheets.setHeaderHidden(True)
        self.sheets.setMinimumWidth(230)
        open_on_click(self.sheets)
        self.sheets.currentItemChanged.connect(lambda *_: self.show_selected())
        splitter.addWidget(self.sheets)

        viewer = QWidget()
        viewer_layout = QVBoxLayout(viewer)
        viewer_layout.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        tools.addWidget(QLabel(tr("Zoom")))
        self.zoom = QComboBox()
        for key in self.ZOOMS:
            self.zoom.addItem(tr(key), key)
        self.zoom.currentIndexChanged.connect(lambda *_: self._apply_zoom())
        tools.addWidget(self.zoom)
        self.grid = QCheckBox(tr("Grid"))
        self.grid.setChecked(True)
        self.grid.setToolTip(
            tr("Shows or hides the lines between the cells. Without the grid the background columns join into one "
               "continuous picture; in the sprite sheets only the frames disappear.")
        )
        self.grid.toggled.connect(lambda *_: self.show_selected(keep_position=True))
        tools.addWidget(self.grid)
        self.size_label = QLabel("")
        tools.addWidget(self.size_label, 1)
        self.fixes_button = QPushButton()
        self.fixes_button.setToolTip(tr("The wrong sprites you reported (click a sprite)"))
        self.fixes_button.clicked.connect(self.show_fixes)
        self.apply_button = QPushButton(tr("Apply the corrections"))
        self.apply_button.setToolTip(tr("Generates the sheets again from the same sessions, with your corrections"))
        self.apply_button.clicked.connect(self._apply_fixes)
        self._to_reveal: dict | None = None     # correction to show once "Apply the corrections" has finished
        tools.addWidget(self.fixes_button)
        tools.addWidget(self.apply_button)
        self.open_button = QPushButton(tr("Open in the Windows viewer"))
        self.open_button.clicked.connect(self.open_external)
        tools.addWidget(self.open_button)
        viewer_layout.addLayout(tools)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        # dark background on the viewport only: a stylesheet on the QScrollArea also restyled its scroll bars,
        # which became black on black and invisible
        viewport_palette = self.scroll.viewport().palette()
        viewport_palette.setColor(QPalette.ColorRole.Window, QColor("#2b2b33"))
        self.scroll.viewport().setPalette(viewport_palette)
        self.scroll.viewport().setAutoFillBackground(True)
        self.image = SheetImage()
        self.image.clicked.connect(self._sprite_clicked)
        self.selection: list[list] = []     # cells ([x, y, width, height, object]) of the highlighted sprites
        self.image.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.image.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.image.customContextMenuRequested.connect(self._context_menu)
        self.scroll.setWidget(self.image)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.scroll)
        delete.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        delete.activated.connect(self.discard_selected)
        viewer_layout.addWidget(self.scroll, 1)
        splitter.addWidget(viewer)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([240, 760])   # room for names such as "sheet_sprites_variants_001"
        layout.addWidget(splitter, 1)

        self.pixmap: QPixmap | None = None
        self.current_path: Path | None = None
        self.open_button.setEnabled(False)
        self._load_fixes(None, None, None)

    def load(self, sprites_dir: Path | None, setname: str | None = None, sessions_dir: Path | None = None) -> None:
        place = self._place() if sprites_dir is not None and sprites_dir == self.sprites_dir else None
        self.sheets.clear()
        self._load_fixes(sprites_dir, setname, sessions_dir)
        self.pixmap, self.current_path = None, None
        self.image.clear()
        self.size_label.setText("")
        self.open_button.setEnabled(False)
        sheets = sheet_entries(sprites_dir) if sprites_dir else []
        fonts = font_entries(sprites_dir) if sprites_dir else []
        if not sheets and not fonts:
            self.info.setText(tr("No sheet published for this game (use \"{button}\").").format(
                button=tr("Generate sprite sheets")))
            return
        if sheets:
            text = tr("{n} sheets in {folder}").format(n=len(sheets), folder=sprites_dir)
        else:
            text = tr("{n} font pictures in {folder}").format(n=len(fonts), folder=fonts[0].parent)
        if self.index is not None:
            text += " · " + tr("click a wrong sprite to correct it (Ctrl or Shift + click: several sprites)")
        self.info.setText(text)
        folders: dict[str, QTreeWidgetItem] = {}
        first = None
        for path in sheets:
            relative = path.relative_to(sprites_dir)
            parent = self.sheets.invisibleRootItem()
            if len(relative.parts) > 1:
                folder = str(relative.parent)
                if folder not in folders:
                    folders[folder] = QTreeWidgetItem(self.sheets, [folder])
                    folders[folder].setExpanded(folder == "level1")
                parent = folders[folder]
            item = QTreeWidgetItem(parent, [path.stem])
            item.setData(0, Qt.ItemDataRole.UserRole, str(path))
            first = first or item
        if fonts:
            folder = QTreeWidgetItem(self.sheets, [FONTS_FOLDER])
            for path in fonts:
                item = QTreeWidgetItem(folder, [path.stem])
                item.setData(0, Qt.ItemDataRole.UserRole, str(path))
                first = first or item
            folder.setExpanded(not sheets)
        if first is not None:
            self.sheets.setCurrentItem(first)
        if place is not None:
            self._go_back(place)
        if self._to_reveal is not None and self.index is not None and self.apply_button.isHidden():
            fix, self._to_reveal = self._to_reveal, None
            if self.reveal(fix):
                self.info.setText(text + " · " + tr("green frame = corrected sprites (they may have moved: the sheet "
                                                    "follows the ROM order)"))

    def _apply_fixes(self) -> None:
        """Generate the sheets again, then show the result of the last new correction. A discarded sprite has none: the
        panel stays where it is (see load), it does not go to some older correction."""
        from .sprite_fixes import fix_key, fix_results

        new = self.index.find({fix_key(fix) for fix in self.fixes})     # sprites still in the sheets as they were
        self._to_reveal = self.fixes[-1] if new and fix_results(self.fixes[-1]) else None
        self.regenerate_requested.emit()

    def _place(self) -> tuple | None:
        """What is shown, to find it again after the sheets are made anew: index, sheet, position of the scroll bars,
        centre of the view in pixels of the sheet and zoom."""
        if self.current_path is None or self.pixmap is None or self.pixmap.isNull():
            return None
        bars = self.scroll.horizontalScrollBar().value(), self.scroll.verticalScrollBar().value()
        view = self.scroll.viewport()
        factor = max(1, self.image.width()) / self.pixmap.width()
        centre = (bars[0] + view.width() / 2) / factor, (bars[1] + view.height() / 2) / factor
        return self.index if self._sheet() else None, self.current_path, bars, centre, factor

    def _go_back(self, place: tuple) -> None:
        """The same sheet with the same sprites in the same point of the window: sprites discarded before them have
        moved them."""
        old_index, path, (left, top), (centre_x, centre_y), factor = place
        item = self._sheet_item(path)
        if item is None:
            return
        self.sheets.setCurrentItem(item)
        name = self._sheet()
        if old_index is not None and name is not None:
            cells = {self.index.key(cell[4]): cell for cell in self.index.sheets[name]["cells"]}
            near = sorted(old_index.sheets[name]["cells"], key=lambda cell: (
                abs(cell[1] + cell[3] / 2 - centre_y) + abs(cell[0] + cell[2] / 2 - centre_x)))
            for old in near:
                new = cells.get(old_index.key(old[4]))
                if new is not None:
                    left += round((new[0] - old[0]) * factor)
                    top += round((new[1] - old[1]) * factor)
                    break

        def scroll() -> None:
            self.scroll.horizontalScrollBar().setValue(left)
            self.scroll.verticalScrollBar().setValue(top)

        scroll()
        QTimer.singleShot(0, scroll)        # the bars of a tab not shown yet get their range later

    def _sheet_item(self, path: Path) -> QTreeWidgetItem | None:
        return next((item for item in self.sheets.findItems("", Qt.MatchFlag.MatchContains
                                                            | Qt.MatchFlag.MatchRecursive)
                     if item.data(0, Qt.ItemDataRole.UserRole) == str(path)), None)

    def reveal(self, fix: dict) -> bool:
        """Show the sprite made by a correction in its sheet; False if it is not in the published sheets."""
        from .sprite_fixes import fix_results

        places = self.index.find(fix_results(fix)) if self.index is not None else []
        if not places:
            return False
        name, cell = places[0]
        item = self._sheet_item(self.sprites_dir / name)
        if item is None:
            return False
        self.grid.setChecked(True)          # without the grid the cells are not in their place
        self.sheets.setCurrentItem(item)
        self.selected_cell = cell
        self._show_selected_cell()
        frame = self.image.frame.geometry()
        QTimer.singleShot(0, lambda: self.scroll.ensureVisible(
            frame.center().x(), frame.center().y(), frame.width() // 2 + 60, frame.height() // 2 + 60))
        return True

    def _load_pixmap(self, path: Path) -> QPixmap:
        if self.grid.isChecked():
            return QPixmap(str(path))
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = None        # our own sheets (tall pages)
        try:
            with Image.open(path) as image:
                rgba = hide_grid(np.asarray(image.convert("RGBA")))
        except OSError:
            return QPixmap()
        height, width = rgba.shape[:2]
        data = np.ascontiguousarray(rgba)
        qimage = QImage(data.data, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()
        return QPixmap.fromImage(qimage)

    def show_selected(self, keep_position: bool = False) -> None:
        item = self.sheets.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not value:
            return
        self.current_path = Path(value)
        self.selected_cell = None
        fractions = self._scroll_fractions() if keep_position and self.pixmap is not None else None
        self.pixmap = self._load_pixmap(self.current_path)
        self.open_button.setEnabled(True)
        if self.pixmap.isNull():
            self.image.setText(tr("Cannot open {name}").format(name=self.current_path.name))
            self.size_label.setText("")
            return
        self._mark_corrected()
        self._apply_zoom(keep_position=False)
        if fractions is not None:
            # grid shown / hidden on the same sheet: stay on the same zone
            view = self.scroll.viewport()
            self.scroll.horizontalScrollBar().setValue(int(fractions[0] * self.image.width() - view.width() / 2))
            self.scroll.verticalScrollBar().setValue(int(fractions[1] * self.image.height() - view.height() / 2))
        else:
            # another sheet: start from its top-left corner (title and legend), not where the previous one was
            self.scroll.horizontalScrollBar().setValue(0)
            self.scroll.verticalScrollBar().setValue(0)

    def _scroll_fractions(self) -> tuple[float, float]:
        """Centre of the visible area as a fraction of the shown image (to keep the place when zooming)."""
        image_w, image_h = max(1, self.image.width()), max(1, self.image.height())
        view = self.scroll.viewport()
        centre_x = self.scroll.horizontalScrollBar().value() + view.width() / 2
        centre_y = self.scroll.verticalScrollBar().value() + view.height() / 2
        return min(1.0, centre_x / image_w), min(1.0, centre_y / image_h)

    def _apply_zoom(self, keep_position: bool = True) -> None:
        if self.pixmap is None or self.pixmap.isNull():
            return
        fractions = self._scroll_fractions() if keep_position else None
        factor = self.ZOOMS[self.zoom.currentData()]
        if factor is None:
            width = max(50, self.scroll.viewport().width() - 4)
            factor = min(1.0, width / max(1, self.pixmap.width()))
        if factor == 1.0:
            shown = self.pixmap
        else:
            transform = Qt.TransformationMode.FastTransformation if factor > 1 else Qt.TransformationMode.SmoothTransformation
            shown = self.pixmap.scaled(
                max(1, int(self.pixmap.width() * factor)),
                max(1, int(self.pixmap.height() * factor)),
                Qt.AspectRatioMode.KeepAspectRatio,
                transform,
            )
        self.image.setPixmap(shown)
        self.image.resize(shown.size())
        self._show_selected_cell()
        if fractions is not None:
            # same zone of the sheet at the new zoom
            view = self.scroll.viewport()
            self.scroll.horizontalScrollBar().setValue(int(fractions[0] * shown.width() - view.width() / 2))
            self.scroll.verticalScrollBar().setValue(int(fractions[1] * shown.height() - view.height() / 2))

    # ------------------------------------------------------------------------------------ corrections (sprite_fixes)
    def _load_fixes(self, sprites_dir: Path | None, setname: str | None, sessions_dir: Path | None) -> None:
        from . import game_data, sprite_fixes
        from .sprite_fix_view import SessionArt

        self.sprites_dir = sprites_dir
        self.index = sprite_fixes.SheetIndex.load(sprites_dir) if sprites_dir and setname else None
        self.fixes: list[dict] = []
        self.fixes_path: Path | None = None
        self.art = SessionArt(sessions_dir, self.index)
        if self.index is not None:
            self.fixes_path = game_data.local_game_dir(setname) / game_data.SPRITE_FIXES_FILE
            try:
                self.fixes = sprite_fixes.game_fixes(setname)
            except ValueError as exc:       # not a list of corrections: never overwrite it
                self.index = None
                self._warn(str(exc))
        self._update_fixes()

    def _warn(self, text: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.warning(self, tr("Sprite corrections"), text)

    def _update_fixes(self) -> None:
        from .sprite_fixes import fixes_digest

        self.fixes_button.setVisible(self.index is not None and bool(self.fixes))
        self.fixes_button.setText(tr("Corrections ({n})…").format(n=len(self.fixes)))
        self.apply_button.setVisible(self.index is not None and self.index.fixes != fixes_digest(self.fixes))

    def _sheet(self) -> str | None:
        """Name of the shown sheet in the index, None if its pixels are not in their place (grid lines removed)."""
        if self.index is None or self.current_path is None or self.pixmap is None:
            return None
        name = self.current_path.relative_to(self.sprites_dir).as_posix()
        size = self.index.sheets.get(name, {}).get("size")
        return name if size == [self.pixmap.width(), self.pixmap.height()] else None

    def _mark_corrected(self) -> None:
        """Orange frame and bar on the sprites corrected after the sheet was made, green frame on the results of the
        corrections already in it."""
        from .sprite_fixes import fix_key, fix_results

        name = self._sheet()
        keys = {fix_key(fix) for fix in self.fixes}
        made = set().union(*(fix_results(fix) for fix in self.fixes))
        if name is None or not keys:
            return
        painter = QPainter(self.pixmap)
        for x, y, width, height, number in self.index.sheets[name]["cells"]:
            key = self.index.key(number)
            if key in keys or key in made:
                painter.setPen(QPen(QColor("#ff5a1f" if key in keys else "#35c46a"), 3))
                painter.drawRect(x + 1, y + 1, width - 3, height - 3)
            if key in keys:
                painter.drawLine(x, y + height, x + width, y)
        painter.end()

    def cell_at(self, x: float, y: float) -> list | None:
        """The cell ([x, y, width, height, object]) at a point of the shown (zoomed) image."""
        name = self._sheet()
        if name is None or not self.image.width():
            return None
        factor = self.pixmap.width() / self.image.width()
        return self.index.cell_at(name, int(x * factor), int(y * factor))

    @property
    def selected_cell(self) -> list | None:
        """The sprite chosen last."""
        return self.selection[-1] if self.selection else None

    @selected_cell.setter
    def selected_cell(self, cell: list | None) -> None:
        self.selection = [cell] if cell is not None else []

    def _show_selected_cell(self) -> None:
        if self.pixmap is None or self.pixmap.isNull():
            return
        factor = self.image.width() / max(1, self.pixmap.width())
        boxes = []
        for cell in self.selection:
            x, y, width, height = (round(value * factor) for value in cell[:4])
            boxes.append(QRect(x, y, max(8, width), max(8, height)))
        self.image.frame.setVisible(bool(boxes))
        if boxes:
            self.image.frame.setGeometry(boxes[-1])
        self.image.others = boxes[:-1]
        self.image.update()
        text = f"{self.current_path.name} · {self.pixmap.width()} x {self.pixmap.height()} px"
        if len(boxes) > 1:
            text += " · " + tr("{n} sprites selected: right click for what you can do, Delete to discard them").format(n=len(boxes))
        self.size_label.setText(text)

    def _sprite_clicked(self, position, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        """A left click chooses a sprite and opens its menu; anywhere else it only takes the choice away. With Ctrl it
        adds or removes a sprite, with Shift it takes all those from the last one chosen."""
        cell = self.cell_at(position.x(), position.y())
        if modifiers & Qt.KeyboardModifier.ShiftModifier and cell is not None and self.selection:
            cells = self.index.sheets[self._sheet()]["cells"]
            start, end = cells.index(self.selection[-1]), cells.index(cell)
            step = 1 if end >= start else -1
            added = cells[start:end + step if end + step >= 0 else None:step]
            self.selection = [one for one in self.selection if one not in added] + added
        elif modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            if cell is None:
                return              # a missed click does not lose the choice
            if cell in self.selection:
                self.selection.remove(cell)
            else:
                self.selection.append(cell)
        elif cell is not None:
            self.selected_cell = cell
            self._context_menu(position)
            return
        else:
            self.selected_cell = None
            if self.fix_note() is not None:     # say why no sprite can be chosen
                self._context_menu(position)
                return
        self._show_selected_cell()

    def _context_menu(self, position) -> None:
        if self.pixmap is None or self.pixmap.isNull():
            return
        cell = self.cell_at(position.x(), position.y())
        if cell is None or cell not in self.selection:      # on one of several: the menu is for all of them
            self.selected_cell = cell
        self._show_selected_cell()
        menu = self.fix_menu(position.x(), position.y())
        if menu is not None:
            menu.exec(self.image.mapToGlobal(position))

    def fix_note(self) -> str | None:
        """Why the sprites of the shown sheet cannot be corrected, None if they can (or there is nothing to say)."""
        if self.current_path is None or self.sprites_dir is None:
            return None
        if self.index is None and not any((self.sprites_dir / name).is_file() for name in CORRECTABLE_REPORTS):
            return tr("Corrections work only on CPS-1, CPS-2, Neo Geo and Mega Drive sheets")
        if not self.current_path.name.startswith("sheet_sprites"):
            return tr("This is a background sheet: corrections are for the sprite sheets")
        if self.index is None:
            return tr("These sheets were made before the corrections existed: press Generate sprite sheet once, then "
                      "you can correct them")
        if self._sheet() is None and not self.grid.isChecked():
            return tr("Turn the grid on to correct a sprite")
        return None

    def fix_menu(self, x: float, y: float) -> QMenu | None:
        """What can be wrong with the sprite at a point of the image."""
        from . import sprite_fixes

        if self.pixmap is None or self.pixmap.isNull():
            return None
        menu = FixMenu(self)
        note = self.fix_note()
        if note is not None:
            menu.addAction(note).setEnabled(False)
            return menu
        if self._sheet() is None:
            return None
        cell = self.cell_at(x, y)
        if cell is None:
            return None
        if len(self.selection) > 1 and cell in self.selection:
            self._selection_menu(menu)
            return menu
        number = cell[4]
        key = self.index.key(number)
        kinds = {fix["type"] for fix in self.fixes if sprite_fixes.fix_key(fix) == key}
        if kinds & {sprite_fixes.SPLIT, sprite_fixes.DISCARD}:
            menu.addAction(tr("Already corrected: apply the corrections to see the result")).setEnabled(False)
        else:
            if not kinds and len(self.index.objects[number]) > 1:
                menu.addAction(tr("Merged together…"), lambda: self.correct(number, sprite_fixes.SPLIT))
                menu.addAction(tr("Extra piece to remove…"),
                               lambda: self.correct(number, sprite_fixes.SPLIT, remove=True))
            menu.addAction(tr("Missing parts…"), lambda: self.correct(number, sprite_fixes.JOIN))
            if not kinds:
                menu.add_discard(tr("Discard from the sheets"), lambda: self.correct(number, sprite_fixes.DISCARD))
        if kinds:
            menu.addAction(tr("Remove the correction"), lambda: self.set_fixes(
                [fix for fix in self.fixes if sprite_fixes.fix_key(fix) != key]))
        return menu

    def _selected_numbers(self) -> tuple[list[int], set]:
        """The chosen sprites without a correction, and the keys of those with one."""
        from . import sprite_fixes

        corrected = {sprite_fixes.fix_key(fix) for fix in self.fixes}
        numbers = {self.index.key(cell[4]): cell[4] for cell in self.selection}     # mirrored or repeated: once
        return [number for key, number in numbers.items() if key not in corrected], corrected & set(numbers)

    def discard_selected(self) -> None:
        """The Delete key: discard the chosen sprites (those already corrected stay as they are)."""
        from . import sprite_fixes

        if self._sheet() is None or not self.selection:
            return
        wrong, _ = self._selected_numbers()
        if wrong:
            self.set_fixes(self.fixes + [sprite_fixes.discard_fix(self.index.pose(number)) for number in wrong])

    def _selection_menu(self, menu: FixMenu) -> None:
        """What can be done to several sprites at once: discard those without a correction, undo the others."""
        from . import sprite_fixes

        wrong, undo = self._selected_numbers()
        if wrong:
            menu.add_discard(tr("Discard from the sheets ({n})").format(n=len(wrong)), self.discard_selected)
        if undo:
            menu.addAction(tr("Remove the corrections ({n})").format(n=len(undo)), lambda: self.set_fixes(
                [fix for fix in self.fixes if sprite_fixes.fix_key(fix) not in undo]))

    def correct(self, number: int, kind: str, remove: bool = False) -> None:
        """Ask the details of a correction and add it."""
        from . import sprite_fixes
        from .sprite_fix_view import JoinDialog, SplitDialog

        if kind == sprite_fixes.DISCARD:
            self.set_fixes(self.fixes + [sprite_fixes.discard_fix(self.index.pose(number))])
            return
        names = [self.index.sessions[self.index.frames[frame]["session"]] for frame in self.index.seen[number]]
        if not self.art.exists(names[0]):
            self._warn(tr("The captured session of this sprite is no longer there: {name}").format(name=names[0]))
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)    # the graphics ROM is decoded once
        try:
            dialog = (SplitDialog(self.index, self.art(names[0]), number, self, remove)
                      if kind == sprite_fixes.SPLIT
                      else JoinDialog(self.index, self.art, number, self))
        finally:
            QGuiApplication.restoreOverrideCursor()
        if dialog.exec():
            self.set_fixes(self.fixes + dialog.fixes())
        dialog.deleteLater()

    def set_fixes(self, fixes: list[dict]) -> None:
        from .sprite_fixes import save_fixes

        try:
            save_fixes(self.fixes_path, fixes)
        except OSError as exc:
            self._warn(tr("Cannot save the corrections: {error}").format(error=exc))
            return
        self.fixes = fixes
        self._update_fixes()
        self.show_selected(keep_position=True)

    def show_fixes(self) -> None:
        from . import sprite_fixes
        from .sprite_fix_view import FixesDialog

        session = self.index.sessions[0]
        dialog = FixesDialog(self.fixes, self.art(session) if self.art.exists(session) else None, self,
                             lambda fix: bool(self.index.find(sprite_fixes.fix_results(fix))), self.index.rotation)
        if dialog.exec():
            if dialog.remaining != self.fixes:
                self.set_fixes(dialog.remaining)
            if dialog.to_show is not None:
                self.reveal(dialog.to_show)
        dialog.deleteLater()

    def open_external(self) -> None:
        if self.current_path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current_path)))
