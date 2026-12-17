"""The Animations tab and the dialogs of the guided animations (experimental, see pysg/animation_studio.py).

AnimationPanel: per stretch session, the user's own animations and the proposals found automatically, each with
its label (reliable / to check, the reasons in the tooltip), played with the game's timing.
PickObjectDialog: the stretch's screenshots; a click on an object gives the frame and the point to follow.
TrackDialog: the steps of the followed object in time order; the selected steps make the animation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter,
    QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import animation_studio as studio
from . import orientation
from .animations import reliable
from .i18n import N_, ntr, tr
from .stretch_view import session_screen, session_turn, shot_frames, shot_image
from .tree_clicks import open_on_click

KIND_TITLES = {
    "custom": N_("My animations"),
    "cycles": N_("Cycles"),
    "actions": N_("Actions"),
    "part_cycles": N_("Part cycles"),
    "one_shots": N_("One-shot animations"),
}
# reason for doubt -> (label, explanation)
FLAG_TEXTS = {
    "fused": (N_("Possible fusion"), N_("A pose is made of big pieces apart: maybe two objects taken as one.")),
    "size_jump": (N_("Size jumps"), N_("The size jumps between two poses: two objects joined, or one split.")),
    "palette_change": (N_("Palette changed"), N_("The poses share no palette: maybe not the same object.")),
    "gaps": (N_("Tracking interrupted"), N_("The object is missing for a few frames (blinking, or lost).")),
    "few_repeats": (N_("Seen few times"), N_("Seen repeating only twice: it may be a coincidence.")),
    "seen_once": (N_("Seen once"), N_("Seen only once in the stretch.")),
    "stretch_edge": (N_("Maybe incomplete"), N_("It starts or ends with the stretch: it may be cut.")),
    "screen_edge": (N_("Leaves the screen"), N_("It touches the edge of the screen: part of it may be hidden.")),
    "merged": (N_("Joined to similar ones"), N_("Similar animations (mirrored, from another pose) counted as one.")),
}
RELIABLE_COLOR, DOUBT_COLOR = "#3fb950", "#d29922"
ITEM_ROLE = Qt.ItemDataRole.UserRole
FOLDER_ROLE = Qt.ItemDataRole.UserRole + 1


def flags_text(flags: list[str]) -> str:
    """The reasons for doubt, one per line."""
    return "\n".join(f"• {tr(FLAG_TEXTS[flag][0])}: {tr(FLAG_TEXTS[flag][1])}" for flag in flags if flag in FLAG_TEXTS)


def animation_sessions(animations_dir: Path | None) -> list[dict]:
    """The stretch sessions with animations of a game, newest first:
    {"session", "folder", "setname", "fps", "kinds": {kind: [entry + "path"]}}; "custom" = the user's animations."""
    if not animations_dir or not Path(animations_dir).is_dir():
        return []
    result = []
    for folder in Path(animations_dir).iterdir():
        if not folder.is_dir():
            continue
        kinds: dict[str, list[dict]] = {}
        custom = []
        for info_path in sorted((folder / studio.CUSTOM).glob("*.json")):
            try:
                info = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            animated = info_path.with_suffix(".png")
            if animated.is_file():
                custom.append({"file": animated.name, "path": animated, "title": info.get("name", animated.stem),
                               "poses": len(info.get("poses") or []),
                               "durations": [pose.get("frames", 6) for pose in info.get("poses") or []],
                               "flags": [], "custom": True, "fps": info.get("fps", studio.DEFAULT_FPS)})
        if custom:
            kinds["custom"] = custom
        report = studio.load_proposals(folder) or {}
        for kind in studio.KINDS:
            entries = []
            for entry in report.get(kind) or []:
                path = folder / studio.PROPOSALS / str(entry.get("file", ""))
                if isinstance(entry, dict) and path.is_file():
                    entries.append(dict(entry, path=path, title=entry.get("name") or Path(entry["file"]).stem,
                                        fps=report.get("fps", studio.DEFAULT_FPS)))
            if entries:
                kinds[kind] = entries
        if kinds or (folder / studio.TRACKS).is_dir():
            times = [path.stat().st_mtime for path in folder.iterdir()]
            result.append({"session": folder.name, "folder": folder, "kinds": kinds,
                           "setname": str(report.get("setname") or Path(animations_dir).parent.name),
                           "time": max(times, default=0)})
    return sorted(result, key=lambda session: -session["time"])


def load_animation_frames(path: Path) -> list[np.ndarray]:
    """The frames of an animated PNG as (h, w, 4) RGBA arrays."""
    from PIL import Image

    frames = []
    with Image.open(path) as image:
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            frames.append(np.asarray(image.convert("RGBA")).copy())
    return frames


def rgba_image(array: np.ndarray) -> QImage:
    array = np.ascontiguousarray(array)
    return QImage(array.data, array.shape[1], array.shape[0], array.shape[1] * 4,
                  QImage.Format.Format_RGBA8888).copy()


def on_common_feet(poses: list[np.ndarray]) -> list[np.ndarray]:
    """RGBA poses placed on one canvas with the bottom centre of each on the same point (as the exported files)."""
    width = max(pose.shape[1] for pose in poses)
    height = max(pose.shape[0] for pose in poses)
    result = []
    for pose in poses:
        canvas = np.zeros((height, width, 4), np.uint8)
        left = (width - pose.shape[1]) // 2
        canvas[height - pose.shape[0]:, left:left + pose.shape[1]] = pose
        result.append(canvas)
    return result


class Player(QWidget):
    """Plays RGBA frames with durations in frames of the game; pause, step, speed, zoom."""

    ZOOMS = {"200%": 2, "100%": 1, "400%": 4}     # first = default
    SPEEDS = {"100%": 1.0, "50%": 0.5, "25%": 0.25}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tools = QHBoxLayout()
        self.play_button = QPushButton(tr("Pause"))
        self.play_button.clicked.connect(self.toggle_play)
        self.previous_button = QPushButton("<")
        self.previous_button.setToolTip(tr("Previous pose"))
        self.previous_button.clicked.connect(lambda: self.step(-1))
        self.next_button = QPushButton(">")
        self.next_button.setToolTip(tr("Next pose"))
        self.next_button.clicked.connect(lambda: self.step(1))
        for widget in (self.play_button, self.previous_button, self.next_button):
            self.tools.addWidget(widget)
        self.tools.addWidget(QLabel(tr("Speed")))
        self.speed = QComboBox()
        for key in self.SPEEDS:
            self.speed.addItem(key, key)
        self.speed.currentIndexChanged.connect(lambda *_: self._schedule())
        self.tools.addWidget(self.speed)
        self.tools.addWidget(QLabel(tr("Zoom")))
        self.zoom = QComboBox()
        for key in self.ZOOMS:
            self.zoom.addItem(key, key)
        self.zoom.currentIndexChanged.connect(lambda *_: self._show_frame())
        self.tools.addWidget(self.zoom)
        self.tools.addStretch(1)
        layout.addLayout(self.tools)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        viewport_palette = self.scroll.viewport().palette()
        viewport_palette.setColor(QPalette.ColorRole.Window, QColor("#2b2b33"))
        self.scroll.viewport().setPalette(viewport_palette)
        self.scroll.viewport().setAutoFillBackground(True)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image)
        layout.addWidget(self.scroll, 1)
        # its text changes at every pose: ignored by the layout's width, or the splitters would move while playing
        self.pose_label = QLabel("")
        self.pose_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.pose_label)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.step(1, keep_playing=True))
        self.frames: list[QImage] = []
        self.durations: list[int] = []
        self.fps = studio.DEFAULT_FPS
        self.index = 0
        self.playing = True
        self._set_controls(False)

    def _set_controls(self, enabled: bool) -> None:
        for widget in (self.play_button, self.previous_button, self.next_button):
            widget.setEnabled(enabled)

    def clear(self, text: str = "") -> None:
        self.timer.stop()
        self.frames, self.durations = [], []
        self.image.clear()
        self.image.setText(text)
        self.pose_label.setText("")
        self._set_controls(False)

    def show_frames(self, arrays: list[np.ndarray], durations: list[int], fps: float) -> None:
        self.timer.stop()
        if not arrays:
            self.clear()
            return
        self.frames = [rgba_image(array) for array in arrays]
        durations = [int(duration) for duration in durations]
        self.durations = durations if len(durations) == len(self.frames) else [6] * len(self.frames)
        self.fps = float(fps) or studio.DEFAULT_FPS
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


class AnimationPanel(QWidget):
    """Animations of the stretch sessions of a game: the user's own and the proposals, with their labels."""

    new_animation_requested = Signal(str)     # the stretch session's name

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.info = QLabel(tr("Select a game."))
        self.info.setWordWrap(True)
        top.addWidget(self.info, 1)
        self.reliable_only = QCheckBox(tr("Only reliable"))
        self.reliable_only.setToolTip(tr("Hides the proposals with a reason for doubt"))
        self.reliable_only.toggled.connect(lambda *_: self._apply_filter())
        top.addWidget(self.reliable_only)
        self.new_button = QPushButton(tr("Identify animation…"))
        self.new_button.setToolTip(tr("Click an object on a screenshot of the stretch: its poses are listed in order "
                                      "with their durations and you choose the ones that make the animation."))
        self.new_button.clicked.connect(self._new_animation)
        top.addWidget(self.new_button)
        layout.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(260)
        open_on_click(self.tree)
        # the names take the width of the panel (dragging the divider shows more), the label keeps its own
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_: self.show_selected())
        splitter.addWidget(self.tree)
        viewer = QWidget()
        viewer_layout = QVBoxLayout(viewer)
        viewer_layout.setContentsMargins(0, 0, 0, 0)
        self.player = Player()
        self.open_button = QPushButton(tr("Show in folder"))
        self.open_button.setToolTip(tr("Opens the folder of the animation with its file selected"))
        self.open_button.clicked.connect(self.open_folder)
        self.player.tools.addWidget(self.open_button)
        self.gif_button = QPushButton(tr("Export GIF…"))
        self.gif_button.setToolTip(tr("Saves the shown animation as an animated GIF with the game's timing and a "
                                      "transparent background (to share it or use it in other programs)."))
        self.gif_button.clicked.connect(self.export_gif)
        self.gif_button.setEnabled(False)
        self.player.tools.addWidget(self.gif_button)
        self.rename_button = QPushButton(tr("Rename…"))
        self.rename_button.setToolTip(tr("Gives the shown animation a name"))
        self.rename_button.clicked.connect(self.rename_selected)
        self.player.tools.addWidget(self.rename_button)
        self.delete_button = QPushButton(tr("Delete"))
        self.delete_button.setToolTip(tr("Moves the shown animation to the Recycle Bin"))
        self.delete_button.clicked.connect(self.delete_selected)
        self.player.tools.addWidget(self.delete_button)
        viewer_layout.addWidget(self.player, 1)
        self.reasons = QLabel("")
        self.reasons.setWordWrap(True)
        self.reasons.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        viewer_layout.addWidget(self.reasons)
        splitter.addWidget(viewer)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([300, 700])
        layout.addWidget(splitter, 1)
        self.current_file: Path | None = None
        self.folder: Path | None = None
        self.sessions: list[dict] = []
        self.new_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.gif_button.setEnabled(False)
        self.rename_button.setEnabled(False)
        self.delete_button.setEnabled(False)
        self.animations_dir: Path | None = None

    def load(self, animations_dir: Path | None, select: Path | None = None) -> None:
        self.animations_dir = Path(animations_dir) if animations_dir else None
        self.tree.clear()
        self.player.clear()
        self.reasons.setText("")
        self.current_file = None
        self.current_data = None
        self.gif_button.setEnabled(False)
        self.rename_button.setEnabled(False)
        self.delete_button.setEnabled(False)
        self.sessions = animation_sessions(animations_dir)
        if not self.sessions:
            self.info.setText(tr("No animation for this game: select a recorded game or an automatic tour in the "
                                 "Sessions tab and press \"{button}\".").format(button=tr("Extract animations…")))
            self.new_button.setEnabled(False)
            self.open_button.setEnabled(False)
            return
        total = sum(len(entries) for session in self.sessions for entries in session["kinds"].values())
        self.info.setText(ntr("{n} animation in {folder}", "{n} animations in {folder}", total).format(
            n=total, folder=animations_dir))
        chosen = None
        for number, session in enumerate(self.sessions):
            session_item = QTreeWidgetItem(self.tree, [session["session"], ""])
            session_item.setData(0, FOLDER_ROLE, str(session["folder"]))
            session_item.setToolTip(0, session["session"])
            session_item.setExpanded(number == 0)
            for kind, entries in session["kinds"].items():
                kind_item = QTreeWidgetItem(session_item, [f"{tr(KIND_TITLES[kind])} ({len(entries)})", ""])
                kind_item.setData(0, FOLDER_ROLE, str(session["folder"]))
                kind_item.setExpanded(number == 0 and kind == next(iter(session["kinds"])))
                for entry in entries:
                    poses = ntr("{n} pose", "{n} poses", int(entry.get("poses") or 0)).format(n=entry.get("poses") or 0)
                    item = QTreeWidgetItem(kind_item, [f"{entry['title']} · {poses}", ""])
                    item.setData(0, ITEM_ROLE, {"path": str(entry["path"]), "durations": entry.get("durations") or [],
                                                "fps": entry.get("fps", studio.DEFAULT_FPS),
                                                "flags": list(entry.get("flags") or []),
                                                "custom": bool(entry.get("custom")), "count": entry.get("count")})
                    item.setData(0, FOLDER_ROLE, str(session["folder"]))
                    if not entry.get("custom"):
                        self._label(item, entry.get("flags") or [])
                    if select is not None and Path(entry["path"]) == select:
                        chosen = item
                    chosen = chosen or (item if select is None else None)
        self.tree.resizeColumnToContents(1)
        self._apply_filter()
        current = chosen or self.tree.topLevelItem(0)
        if current is not None:
            self.tree.setCurrentItem(current)
        self.new_button.setEnabled(True)

    def _label(self, item: QTreeWidgetItem, flags: list[str]) -> None:
        """Second column: reliable (green) or to check (amber), the reasons in the tooltip."""
        good = reliable(flags)
        item.setText(1, tr("Reliable") if good else tr("To check"))
        item.setForeground(1, QColor(RELIABLE_COLOR if good else DOUBT_COLOR))
        tip = flags_text(flags) or tr("No reason for doubt found.")
        item.setToolTip(0, tip)
        item.setToolTip(1, tip)

    def _apply_filter(self) -> None:
        only = self.reliable_only.isChecked()
        for s in range(self.tree.topLevelItemCount()):
            session_item = self.tree.topLevelItem(s)
            for k in range(session_item.childCount()):
                kind_item = session_item.child(k)
                for i in range(kind_item.childCount()):
                    item = kind_item.child(i)
                    data = item.data(0, ITEM_ROLE) or {}
                    item.setHidden(only and not data.get("custom") and not reliable(data.get("flags") or []))

    def selected_session(self) -> str | None:
        item = self.tree.currentItem()
        folder = item.data(0, FOLDER_ROLE) if item is not None else None
        if folder is None and self.sessions:
            folder = str(self.sessions[0]["folder"])
        return Path(folder).name if folder else None

    def _new_animation(self) -> None:
        session = self.selected_session()
        if session:
            self.new_animation_requested.emit(session)

    def show_selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        folder = item.data(0, FOLDER_ROLE)
        self.folder = Path(folder) if folder else None
        self.open_button.setEnabled(self.folder is not None)
        data = item.data(0, ITEM_ROLE)
        self.current_data = data or None
        for button in (self.gif_button, self.rename_button, self.delete_button):
            button.setEnabled(bool(data))
        if not data:
            self.current_file = None
            self.reasons.setText("")
            return
        path = Path(data["path"])
        try:
            arrays = load_animation_frames(path)
        except OSError:
            self.player.clear(tr("Cannot open {name}").format(name=path.name))
            return
        self.current_file = path
        self.player.show_frames(arrays, data["durations"], data["fps"])
        if data.get("custom"):
            self.reasons.setText(tr("Made by you."))
        elif data["flags"]:
            self.reasons.setText(flags_text(data["flags"]))
        else:
            self.reasons.setText(tr("Reliable: no reason for doubt found."))

    def export_gif(self) -> None:
        """The shown animation as an animated GIF, where the user chooses (next to the animation by default)."""
        data = getattr(self, "current_data", None)
        if not data or self.current_file is None:
            return
        from PySide6.QtWidgets import QFileDialog

        target, _ = QFileDialog.getSaveFileName(self, tr("Export GIF"), str(self.current_file.with_suffix(".gif")),
                                                tr("GIF images (*.gif)"))
        if not target:
            return
        try:
            frames = load_animation_frames(self.current_file)
            durations = list(data["durations"]) or [1] * len(frames)
            written = studio.save_gif(Path(target), frames, durations[:len(frames)], data["fps"])
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Export GIF"), str(exc))
            return
        self.reasons.setText(tr("GIF saved: {path}").format(path=written))

    def rename_selected(self) -> None:
        item = self.tree.currentItem()
        if self.current_file is None or item is None:
            return
        from PySide6.QtWidgets import QInputDialog

        current = item.text(0).rsplit(" · ", 1)[0]
        name, ok = QInputDialog.getText(self, tr("Rename animation"), tr("Name:"), text=current)
        if not ok or not name.strip() or name.strip() == current:
            return
        try:
            renamed = studio.rename_animation(self.current_file, name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Rename animation"), str(exc))
            return
        self.load(self.animations_dir, select=renamed)

    def delete_selected(self) -> None:
        item = self.tree.currentItem()
        if self.current_file is None or item is None:
            return
        name = item.text(0).rsplit(" · ", 1)[0]
        answer = QMessageBox.question(
            self, tr("Delete animation"),
            tr("Move the animation {name} to the Recycle Bin?").format(name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        from PySide6.QtCore import QFile

        def to_trash(file: Path) -> None:
            if not QFile.moveToTrash(str(file)):
                file.unlink()

        following = self.tree.itemBelow(item) or self.tree.itemAbove(item)
        data = following.data(0, ITEM_ROLE) if following is not None else None
        try:
            studio.delete_animation(self.current_file, to_trash)
        except OSError as exc:
            QMessageBox.warning(self, tr("Delete animation"), str(exc))
            return
        self.load(self.animations_dir, select=Path(data["path"]) if data else None)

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


class ClickableImage(QLabel):
    clicked = Signal(int, int)          # screen coordinates (unscaled)

    def __init__(self, scale: float):
        super().__init__()
        self.scale = scale
        self.marker: QPoint | None = None
        self.picture: QImage | None = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def show_image(self, image: QImage | None) -> None:
        self.picture = image
        self.marker = None
        self._paint()

    def mousePressEvent(self, event) -> None:
        if self.picture is None:
            return
        x, y = int(event.position().x() / self.scale), int(event.position().y() / self.scale)
        if 0 <= x < self.picture.width() and 0 <= y < self.picture.height():
            self.marker = QPoint(x, y)
            self._paint()
            self.clicked.emit(x, y)

    def _paint(self) -> None:
        if self.picture is None:
            self.setText(tr("(no screenshot)"))
            return
        pixmap = QPixmap.fromImage(self.picture).scaled(round(self.picture.width() * self.scale),
                                                        round(self.picture.height() * self.scale))
        if self.marker is not None:
            painter = QPainter(pixmap)
            painter.setPen(QPen(QColor(255, 60, 60), 2))
            x, y = round(self.marker.x() * self.scale), round(self.marker.y() * self.scale)
            painter.drawLine(x - 12, y, x + 12, y)
            painter.drawLine(x, y - 12, x, y + 12)
            painter.end()
        self.setPixmap(pixmap)


class PickObjectDialog(QDialog):
    """A screenshot of the stretch and a click on the object to animate."""

    SCALE = 2
    OTHER_ROWS = 200        # pixels left to the texts, the buttons and the title bar

    def __init__(self, session: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Identify animation"))
        self.session = session
        self.shots = shot_frames(session)
        self.point: tuple[int, int] | None = None
        layout = QVBoxLayout(self)
        intro = QLabel(tr("Choose a screenshot where the object is clearly visible and click on it: the app follows it "
                          "through the stretch and lists its poses."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        top = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(0, len(self.shots) - 1))
        self.slider.setValue(len(self.shots) // 2)
        top.addWidget(self.slider, 1)
        self.frame_label = QLabel()
        top.addWidget(self.frame_label)
        layout.addLayout(top)
        self.turn = session_turn(session)
        high = orientation.turn_size(session_screen(session), self.turn)[1]     # 384 lines where the monitor is turned
        room = self.screen().availableGeometry().height() - self.OTHER_ROWS
        self.image = ClickableImage(max(1.0, min(self.SCALE, room * 2 // max(high, 1) / 2)))
        layout.addWidget(self.image)
        self.hint = QLabel(tr("Click on the object."))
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
        self.ok_button.setEnabled(False)
        self.frame_label.setText(tr("frame {frame}").format(frame=shot) if shot is not None else "")
        self.image.show_image(shot_image(self.session, shot) if shot is not None else None)

    def _clicked(self, x: int, y: int) -> None:
        self.point = (x, y)
        self.ok_button.setEnabled(True)
        self.hint.setText(tr("Point {x}, {y}: press OK to follow the object.").format(x=x, y=y))

    def selection(self) -> tuple[int, int, int] | None:
        """(screenshot frame number, x, y) or None; x, y as in video memory, whichever way the picture is shown."""
        shot = self.current_shot()
        if shot is None or self.point is None:
            return None
        x, y = orientation.unturn_point(*self.point, session_screen(self.session), self.turn)
        return shot, x, y


class TrackDialog(QDialog):
    """The steps of a followed object; the selected ones (in time order) make the animation."""

    ICON_SCALE = 2

    def __init__(self, track_file: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Identify animation"))
        self.resize(980, 700)
        self.track_file = Path(track_file)
        self.data = studio.load_track(self.track_file)
        self.written: list[Path] = []
        from PIL import Image

        self.poses = [np.asarray(Image.open(self.track_file.parent / pose["file"]).convert("RGBA"))
                      for pose in self.data["poses"]]
        layout = QVBoxLayout(self)
        steps = len(self.data["runs"])
        intro = QLabel(tr("{steps} steps ({poses} different poses) in time order, each with its duration in frames. "
                          "Select the steps that make the animation: click, Shift+click for a range, Ctrl+click to add "
                          "or remove one.").format(steps=steps, poses=len(self.poses)))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setFlow(QListWidget.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        largest = max(max(pose.shape[0], pose.shape[1]) for pose in self.poses) if self.poses else 32
        side = min(160, largest * self.ICON_SCALE)
        self.list.setIconSize(QSize(side, side))
        icons = [QIcon(QPixmap.fromImage(rgba_image(pose)).scaled(
            pose.shape[1] * self.ICON_SCALE, pose.shape[0] * self.ICON_SCALE, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation)) for pose in self.poses]
        for number, run in enumerate(self.data["runs"]):
            item = QListWidgetItem(icons[run["pose"]], f"{number + 1} · {run['frames']}f")
            item.setToolTip(tr("Step {n}: pose {pose}, {frames} frames from frame {first}").format(
                n=number + 1, pose=run["pose"] + 1, frames=run["frames"], first=run["first"]))
            item.setData(ITEM_ROLE, number)
            self.list.addItem(item)
        self.list.itemSelectionChanged.connect(self._selection_changed)
        splitter.addWidget(self.list)
        self.player = Player()
        splitter.addWidget(self.player)
        splitter.setSizes([420, 260])
        layout.addWidget(splitter, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel(tr("Name")))
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("e.g. run, jump, death"))
        # a name ready: Generate only needs the steps (the text is selected, typing replaces it)
        custom = self.track_file.parent.parent.parent / studio.CUSTOM
        number = 1
        while (custom / f"animation_{number}.png").exists():
            number += 1
        self.name.setText(f"animation_{number}")
        self.name.selectAll()
        bottom.addWidget(self.name, 1)
        self.summary = QLabel("")
        bottom.addWidget(self.summary)
        layout.addLayout(bottom)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.generate_button = buttons.addButton(tr("Generate"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.generate_button.setEnabled(False)
        buttons.accepted.connect(self.generate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.name.textChanged.connect(lambda *_: self._update_button())

    def selected_steps(self) -> list[int]:
        return sorted(item.data(ITEM_ROLE) for item in self.list.selectedItems())

    def _selection_changed(self) -> None:
        steps = self.selected_steps()
        runs = [self.data["runs"][step] for step in steps]
        if runs:
            self.player.show_frames(on_common_feet([self.poses[run["pose"]] for run in runs]),
                                    [run["frames"] for run in runs], studio.DEFAULT_FPS)
        else:
            self.player.clear(tr("Select the steps of the animation."))
        frames = sum(run["frames"] for run in runs)
        self.summary.setText(tr("{steps} steps, {frames} frames").format(steps=len(runs), frames=frames))
        self._update_button()

    def _update_button(self) -> None:
        steps, named = bool(self.selected_steps()), bool(self.name.text().strip())
        self.generate_button.setEnabled(steps and named)
        self.generate_button.setToolTip("" if steps and named else
                                        tr("Select the steps of the animation.") if not steps else
                                        tr("Give the animation a name."))

    def generate(self) -> None:
        name = self.name.text().strip()
        steps = self.selected_steps()
        if not name or not steps:
            return
        target = self.track_file.parent.parent.parent / studio.CUSTOM / f"{studio.safe_name(name)}.png"
        if target.exists() and QMessageBox.question(
                self, tr("Identify animation"), tr("An animation named {name} exists: replace it?").format(
                    name=target.stem), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.written = studio.export_animation(self.track_file, steps, name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Identify animation"), str(exc))
            return
        self.accept()
