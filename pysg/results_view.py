"""Result browsers for the desktop app: extracted audio with a player, published sprite/tile sheets with a viewer."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QUrl

from .i18n import N_, ntr, tr
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPalette, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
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
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.sliderMoved.connect(self.player.setPosition)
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
        if not self.position.isSliderDown():
            self.position.setValue(position)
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


class SpritePanel(QWidget):
    """Published sheets grouped by folder, with a zoomable viewer."""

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
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.image)
        viewer_layout.addWidget(self.scroll, 1)
        splitter.addWidget(viewer)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([240, 760])   # room for names such as "sheet_sprites_variants_001"
        layout.addWidget(splitter, 1)

        self.pixmap: QPixmap | None = None
        self.current_path: Path | None = None
        self.open_button.setEnabled(False)

    def load(self, sprites_dir: Path | None) -> None:
        self.sheets.clear()
        self.pixmap, self.current_path = None, None
        self.image.clear()
        self.size_label.setText("")
        self.open_button.setEnabled(False)
        sheets = sheet_entries(sprites_dir) if sprites_dir else []
        if not sheets:
            self.info.setText(tr("No sheet published for this game (use \"{button}\").").format(
                button=tr("Generate sprite sheets")))
            return
        self.info.setText(tr("{n} sheets in {folder}").format(n=len(sheets), folder=sprites_dir))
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
        if first is not None:
            self.sheets.setCurrentItem(first)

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
        fractions = self._scroll_fractions() if keep_position and self.pixmap is not None else None
        self.pixmap = self._load_pixmap(self.current_path)
        self.open_button.setEnabled(True)
        if self.pixmap.isNull():
            self.image.setText(tr("Cannot open {name}").format(name=self.current_path.name))
            self.size_label.setText("")
            return
        self.size_label.setText(f"{self.current_path.name} · {self.pixmap.width()} x {self.pixmap.height()} px")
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
        if fractions is not None:
            # same zone of the sheet at the new zoom
            view = self.scroll.viewport()
            self.scroll.horizontalScrollBar().setValue(int(fractions[0] * shown.width() - view.width() / 2))
            self.scroll.verticalScrollBar().setValue(int(fractions[1] * shown.height() - view.height() / 2))

    def open_external(self) -> None:
        if self.current_path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current_path)))


ANIMATION_KINDS = {
    "moves": N_("Player's moves"),
    "cycles": N_("Cycles"),
    "actions": N_("Actions"),
    "part_cycles": N_("Part cycles"),
    "one_shots": N_("One-shot animations"),
}


def animation_entries(animations_dir: Path) -> list[dict]:
    """Animations of a game, one dict per session folder with an animations_report.json (move probes first,
    then newest):
    {"session", "folder", "fps", "kinds": {kind: [entry + "path", ...]}}."""
    if not animations_dir or not animations_dir.is_dir():
        return []
    result = []
    for folder in animations_dir.iterdir():
        report_path = folder / "animations_report.json"
        if not report_path.is_file():
            continue
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        kinds = {}
        for kind in ANIMATION_KINDS:
            entries = [dict(entry, path=folder / entry["file"]) for entry in report.get(kind) or []
                       if isinstance(entry, dict) and entry.get("file") and (folder / entry["file"]).is_file()]
            if entries:
                kinds[kind] = entries
        if kinds:
            result.append({"session": report.get("session") or folder.name, "folder": folder,
                           "setname": str(report.get("setname") or animations_dir.parent.name),
                           "fps": float(report.get("fps") or 60.0), "kinds": kinds,
                           "time": report_path.stat().st_mtime})
    # move probes first (the player's own animations), then the newest
    return sorted(result, key=lambda session: ("moves" not in session["kinds"], -session["time"]))


def animation_title(entry: dict, index: int) -> str:
    """List label: the move name (with "_rapid"/"_once" as in the file names) or the number."""
    stem = Path(entry["file"]).stem
    name = stem.split("_", 1)[1] if "_" in stem else ""
    poses = ntr("{n} pose", "{n} poses", int(entry.get("poses") or 0)).format(n=entry.get("poses") or 0)
    return f"{name or stem} · {poses}"


def load_animation_frames(path: Path) -> list[np.ndarray]:
    """The frames of an animated PNG as (h, w, 4) RGBA arrays (Pillow composes each frame)."""
    from PIL import Image

    frames = []
    with Image.open(path) as image:
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            frames.append(np.asarray(image.convert("RGBA")).copy())
    return frames


EXPORT_FORMATS = {
    "gif": N_("Animated GIF (*.gif)"),
    "apng": N_("Animated PNG (*.png)"),
    "strip": N_("Strip of the poses (*.png)"),
    "pose": N_("Current pose (*.png)"),
}


def export_animation(frames: list[np.ndarray], durations_ms: list[int], path: Path, kind: str, scale: int = 1,
                     pose: int = 0) -> Path:
    """Write RGBA frames (same size) as an animated GIF or PNG (durations in ms, endless loop), a horizontal strip
    of the poses or one pose; enlarged `scale` times without smoothing (pixel art)."""
    from PIL import Image

    images = [Image.fromarray(np.ascontiguousarray(frame), "RGBA") for frame in frames]
    if scale != 1:
        images = [image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
                  for image in images]
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "pose":
        images[pose].save(path)
    elif kind == "strip":
        strip = Image.new("RGBA", (sum(image.width for image in images), max(image.height for image in images)))
        x = 0
        for image in images:
            strip.paste(image, (x, 0))
            x += image.width
        strip.save(path)
    elif kind == "apng":
        images[0].save(path, format="PNG", save_all=True, append_images=images[1:], duration=durations_ms, loop=0,
                       disposal=1, blend=0)
    else:
        # GIF: index 255 is transparent (alpha below half); the others are the frame's exact colours when there are
        # at most 255 of them (always for these sprites), else a reduced palette
        converted = []
        for image in images:
            rgba = np.asarray(image)
            opaque = rgba[..., 3] >= 128
            colours, inverse = np.unique(rgba[..., :3][opaque], axis=0, return_inverse=True)
            if len(colours) <= 255:
                indexes = np.full(opaque.shape, 255, np.uint8)
                indexes[opaque] = inverse.reshape(-1)
                paletted = Image.fromarray(indexes, "P")
                palette = np.zeros((256, 3), np.uint8)
                palette[:len(colours)] = colours
                paletted.putpalette(palette.reshape(-1).tolist())
            else:
                paletted = image.convert("RGB").quantize(255, method=Image.Quantize.MEDIANCUT)
                paletted.paste(255, mask=Image.fromarray(np.where(opaque, 0, 255).astype(np.uint8), "L"))
            converted.append(paletted)
        converted[0].save(path, format="GIF", save_all=True, append_images=converted[1:], duration=durations_ms,
                          loop=0, disposal=2, transparency=255, optimize=False)
    return path


class AnimationPanel(QWidget):
    """Animations made by `pysg animations` / `pysg moveset`, by session and kind, played with the game's timing."""

    ZOOMS = {"200%": 2, "100%": 1, "400%": 4}     # first = default
    SPEEDS = {"100%": 1.0, "50%": 0.5, "25%": 0.25}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtCore import QTimer

        layout = QVBoxLayout(self)
        self.info = QLabel(tr("Select a game."))
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(230)
        self.tree.currentItemChanged.connect(lambda *_: self.show_selected())
        splitter.addWidget(self.tree)

        viewer = QWidget()
        viewer_layout = QVBoxLayout(viewer)
        viewer_layout.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.play_button = QPushButton(tr("Pause"))
        self.play_button.clicked.connect(self.toggle_play)
        self.previous_button = QPushButton("<")
        self.previous_button.setToolTip(tr("Previous pose"))
        self.previous_button.clicked.connect(lambda: self.step(-1))
        self.next_button = QPushButton(">")
        self.next_button.setToolTip(tr("Next pose"))
        self.next_button.clicked.connect(lambda: self.step(1))
        for widget in (self.play_button, self.previous_button, self.next_button):
            tools.addWidget(widget)
        tools.addWidget(QLabel(tr("Speed")))
        self.speed = QComboBox()
        for key in self.SPEEDS:
            self.speed.addItem(key, key)
        self.speed.currentIndexChanged.connect(lambda *_: self._schedule())
        tools.addWidget(self.speed)
        tools.addWidget(QLabel(tr("Zoom")))
        self.zoom = QComboBox()
        for key in self.ZOOMS:
            self.zoom.addItem(key, key)
        self.zoom.currentIndexChanged.connect(lambda *_: self._show_frame())
        tools.addWidget(self.zoom)
        tools.addStretch(1)
        self.save_button = QPushButton(tr("Save as…"))
        self.save_button.setToolTip(tr("Saves the animation shown: animated GIF, animated PNG, strip of the poses or "
                                       "the current pose; at the zoom shown, with the game's timing"))
        self.save_button.clicked.connect(self.save_as)
        tools.addWidget(self.save_button)
        self.open_button = QPushButton(tr("Show in folder"))
        self.open_button.setToolTip(tr("Opens the folder of the animation with its file selected"))
        self.open_button.clicked.connect(self.open_folder)
        tools.addWidget(self.open_button)
        viewer_layout.addLayout(tools)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        viewport_palette = self.scroll.viewport().palette()
        viewport_palette.setColor(QPalette.ColorRole.Window, QColor("#2b2b33"))
        self.scroll.viewport().setPalette(viewport_palette)
        self.scroll.viewport().setAutoFillBackground(True)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image)
        viewer_layout.addWidget(self.scroll, 1)
        # its text changes at every pose ("4 frames", "10 frames"): on its own line and ignored by the layout's width,
        # or the panel's minimum width would follow it and the window's splitters would move during the playback
        self.pose_label = QLabel("")
        self.pose_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        viewer_layout.addWidget(self.pose_label)
        splitter.addWidget(viewer)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([260, 740])
        layout.addWidget(splitter, 1)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.step(1, keep_playing=True))
        self.frames: list[QImage] = []
        self.durations: list[int] = []
        self.fps = 60.0
        self.index = 0
        self.playing = True
        self.folder: Path | None = None
        self.current_file: Path | None = None
        self.arrays: list[np.ndarray] = []
        self.setname = ""
        self.export_folder: Path | None = None
        self._set_controls(False)

    def _set_controls(self, enabled: bool) -> None:
        for widget in (self.play_button, self.previous_button, self.next_button, self.save_button):
            widget.setEnabled(enabled)
        self.open_button.setEnabled(self.folder is not None)

    def load(self, animations_dir: Path | None) -> None:
        self.timer.stop()
        self.tree.clear()
        self.frames, self.durations, self.folder = [], [], None
        self.image.clear()
        self.pose_label.setText("")
        sessions = animation_entries(animations_dir) if animations_dir else []
        if not sessions:
            self.info.setText(tr("No animation for this game (use \"{button}\").").format(button=tr("Moves")))
            self._set_controls(False)
            return
        total = sum(len(entries) for session in sessions for entries in session["kinds"].values())
        self.info.setText(tr("{n} animations in {folder}").format(n=total, folder=animations_dir))
        first = None
        for number, session in enumerate(sessions):
            session_item = QTreeWidgetItem(self.tree, [session["session"]])
            session_item.setData(0, Qt.ItemDataRole.UserRole + 1, str(session["folder"]))
            session_item.setExpanded(number == 0)
            for kind, entries in session["kinds"].items():
                kind_item = QTreeWidgetItem(session_item, [f"{tr(ANIMATION_KINDS[kind])} ({len(entries)})"])
                kind_item.setData(0, Qt.ItemDataRole.UserRole + 1, str(session["folder"]))
                kind_item.setExpanded(number == 0 and kind == next(iter(session["kinds"])))
                for index, entry in enumerate(entries):
                    item = QTreeWidgetItem(kind_item, [animation_title(entry, index)])
                    item.setData(0, Qt.ItemDataRole.UserRole, {"path": str(entry["path"]),
                                                               "durations": list(entry.get("durations") or []),
                                                               "fps": session["fps"], "count": entry.get("count"),
                                                               "setname": session["setname"]})
                    item.setData(0, Qt.ItemDataRole.UserRole + 1, str(session["folder"]))
                    first = first or item
        if first is not None:
            self.tree.setCurrentItem(first)

    def show_selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        folder = item.data(0, Qt.ItemDataRole.UserRole + 1)
        self.folder = Path(folder) if folder else None
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            self.current_file = None
            self._set_controls(False)
            return
        self.timer.stop()
        try:
            arrays = load_animation_frames(Path(data["path"]))
        except OSError:
            self.frames = []
            self.image.setText(tr("Cannot open {name}").format(name=Path(data["path"]).name))
            self._set_controls(False)
            return
        self.arrays = arrays
        self.current_file = Path(data["path"])
        self.setname = data.get("setname") or ""
        self.frames = [QImage(np.ascontiguousarray(a).data, a.shape[1], a.shape[0], a.shape[1] * 4,
                              QImage.Format.Format_RGBA8888).copy() for a in arrays]
        durations = [int(d) for d in data["durations"]]
        self.durations = durations if len(durations) == len(self.frames) else [6] * len(self.frames)
        self.fps = float(data["fps"]) or 60.0
        self.index = 0
        self._set_controls(True)
        self._show_frame()
        self._schedule()

    def _show_frame(self) -> None:
        if not self.frames:
            return
        frame = self.frames[self.index]
        factor = self.ZOOMS[self.zoom.currentData()]
        pixmap = QPixmap.fromImage(frame)
        if factor != 1:
            pixmap = pixmap.scaled(frame.width() * factor, frame.height() * factor,
                                   Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        self.image.setPixmap(pixmap)
        duration = self.durations[self.index]
        self.pose_label.setText(tr("Pose {i}/{n} · {frames} frames ({ms} ms)").format(
            i=self.index + 1, n=len(self.frames), frames=duration, ms=round(duration * 1000 / self.fps)))

    def _schedule(self) -> None:
        self.timer.stop()
        if self.playing and len(self.frames) > 1:
            speed = self.SPEEDS[self.speed.currentData()]
            self.timer.start(max(1, round(self.durations[self.index] * 1000 / self.fps / speed)))

    def step(self, delta: int, keep_playing: bool = False) -> None:
        if not self.frames:
            return
        if not keep_playing and self.playing:
            self.toggle_play()                    # stepping by hand pauses
        self.index = (self.index + delta) % len(self.frames)
        self._show_frame()
        self._schedule()

    def toggle_play(self) -> None:
        self.playing = not self.playing
        self.play_button.setText(tr("Pause") if self.playing else tr("Play"))
        self._schedule()

    def open_folder(self) -> None:
        """Explorer on the folder with the shown animation's file selected (the session folder otherwise)."""
        target = self.current_file or self.folder
        if target is None:
            return
        if os.name == "nt" and self.current_file is not None:
            import subprocess

            subprocess.Popen(["explorer", "/select,", str(self.current_file)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target if target.is_dir() else target.parent)))

    def save_as(self) -> Path | None:
        """Save the shown animation in the format chosen in the dialog (see export_animation)."""
        if not self.frames or self.current_file is None:
            return None
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QFileDialog

        filters = {tr(label): kind for kind, label in EXPORT_FORMATS.items()}
        folder = self.export_folder or Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation) or Path.home())
        stem = f"{self.setname}_{self.current_file.stem}" if self.setname else self.current_file.stem
        path, chosen = QFileDialog.getSaveFileName(self, tr("Save the animation"), str(folder / f"{stem}.gif"),
                                                   ";;".join(filters))
        if not path:
            return None
        kind = filters.get(chosen, "gif")
        path = Path(path)
        suffix = ".gif" if kind == "gif" else ".png"
        if path.suffix.lower() != suffix:
            path = path.with_suffix(suffix)
        if kind == "strip" and not path.stem.endswith("_strip"):
            path = path.with_name(path.stem + "_strip" + suffix)
        if kind == "pose":
            path = path.with_name(f"{path.stem}_pose{self.index + 1}{suffix}")
        durations = [round(d * 1000 / self.fps) for d in self.durations]
        try:
            export_animation(self.arrays, durations, path, kind, self.ZOOMS[self.zoom.currentData()], self.index)
        except OSError as exc:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, tr("Save the animation"), str(exc))
            return None
        self.export_folder = path.parent
        self.pose_label.setText(tr("Saved: {path}").format(path=path))
        return path
