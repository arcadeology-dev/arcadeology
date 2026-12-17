"""The Maps tab: the zones of the levels published by `pysg maps`, with a viewer for very long pictures."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .i18n import N_, ntr, tr
from .tree_clicks import open_on_click

REPORT = "maps_report.json"
LAYER_ROLE = Qt.ItemDataRole.UserRole + 1       # {scroll layer: name} of an overview
ASIDE = ("interludes", "attract")    # folders that are not levels: last, and not shown first
LAYERS = "maps_layers.json"          # how each overview is made, to show only some layers


def load_report(maps_dir: Path | None) -> dict | None:
    try:
        report = json.loads((maps_dir / REPORT).read_text(encoding="utf-8")) if maps_dir else None
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) and isinstance(report.get("zones"), list) else None


def _checks() -> QBrush:
    """Chequered background: shows where a picture is transparent."""
    tile = QPixmap(16, 16)
    tile.fill(QColor("#2b2b33"))
    painter = QPainter(tile)
    painter.fillRect(0, 0, 8, 8, QColor("#383842"))
    painter.fillRect(8, 8, 8, 8, QColor("#383842"))
    painter.end()
    return QBrush(tile)


class MapView(QAbstractScrollArea):
    """Draws only the visible part: a map can be longer than the 32767 pixels a widget can paint. The left button
    drags it, Ctrl and the wheel change the zoom."""

    zoom_step = Signal(int)                     # +1 = larger, -1 = smaller

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.image = QImage()
        self.factor: float | None = 1.0         # None = fit to the window
        self._background = _checks()
        self._grabbed: QPoint | None = None
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def set_image(self, image: QImage) -> None:
        self.image = image
        self._update_bars()
        self.horizontalScrollBar().setValue(0)
        self.verticalScrollBar().setValue(0)
        self.viewport().update()

    def replace_image(self, image: QImage) -> None:
        """Another picture of the same place: the view does not move."""
        self.image = image
        self.viewport().update()

    @property
    def scale(self) -> float:
        if self.factor is not None or self.image.isNull():
            return self.factor or 1.0
        view = self.viewport()
        return min(1.0, view.width() / self.image.width(), view.height() / self.image.height())

    def set_factor(self, factor: float | None) -> None:
        """The same point of the map stays at the centre."""
        bars, view = (self.horizontalScrollBar(), self.verticalScrollBar()), self.viewport()
        sides = view.width(), view.height()
        centre = [(bar.value() + side / 2) / self.scale for bar, side in zip(bars, sides)]
        self.factor = factor
        self._update_bars()
        for bar, side, point in zip(bars, sides, centre):
            bar.setValue(round(point * self.scale - side / 2))
        self.viewport().update()

    def _update_bars(self) -> None:
        view = self.viewport()
        for bar, shown, side in ((self.horizontalScrollBar(), view.width(), self.image.width()),
                                 (self.verticalScrollBar(), view.height(), self.image.height())):
            bar.setRange(0, max(0, round(side * self.scale) - shown))
            bar.setPageStep(shown)
            bar.setSingleStep(40)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_bars()

    def paintEvent(self, _event) -> None:
        if self.image.isNull():
            return
        painter, view, scale = QPainter(self.viewport()), self.viewport().rect(), self.scale
        left, top = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        # whole pixels of the map that touch the window
        x, y = int(left / scale), int(top / scale)
        part = QRect(x, y, int(view.width() / scale) + 2, int(view.height() / scale) + 2).intersected(self.image.rect())
        target = QRect(round(x * scale) - left, round(y * scale) - top,
                       max(1, round(part.width() * scale)), max(1, round(part.height() * scale)))
        painter.fillRect(target, self._background)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, scale < 1)
        painter.drawImage(target, self.image.copy(part))
        painter.end()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():
                self.zoom_step.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._grabbed = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._grabbed is not None:
            now = event.position().toPoint()
            moved, self._grabbed = now - self._grabbed, now
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - moved.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - moved.y())

    def mouseReleaseEvent(self, _event) -> None:
        self._grabbed = None
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)


def read_image(path: Path) -> QImage:
    """QImage refuses pictures over 256 MB; ours can be that long."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    try:
        with Image.open(path) as image:
            data = np.ascontiguousarray(np.asarray(image.convert("RGBA")))
    except OSError:
        return QImage()
    height, width = data.shape[:2]
    return QImage(data.data, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()


def load_recipes(maps_dir: Path | None) -> dict:
    """{overview file: recipe of `map_overview.compose`}; empty for maps made by an older version."""
    try:
        recipes = json.loads((maps_dir / LAYERS).read_text(encoding="utf-8")) if maps_dir else {}
    except (OSError, ValueError):
        return {}
    return recipes if isinstance(recipes, dict) else {}


def compose_layers(maps_dir: Path, recipe: dict, layers: set[int], rotation: int, cache: dict) -> QImage:
    """The overview with the given scroll layers only. `cache`: {file: picture}, filled with the pictures read."""
    from PIL import Image

    from . import map_overview, orientation

    Image.MAX_IMAGE_PIXELS = None
    numbers = {number for number, piece in enumerate(recipe["pieces"]) if piece["layer"] in layers}
    pictures: list = []
    for number, piece in enumerate(recipe["pieces"]):
        if number in numbers and piece["file"] not in cache:
            with Image.open(maps_dir / piece["file"]) as image:
                data = np.ascontiguousarray(np.asarray(image.convert("RGBA")))
            data = data.view("<u4")[..., 0]
            cache[piece["file"]] = orientation.turn(data, -rotation)
        pictures.append(cache.get(piece["file"]))
    picture = np.ascontiguousarray(orientation.turn(map_overview.compose(recipe, pictures, numbers), rotation))
    height, width = picture.shape
    return QImage(picture.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888).copy()


class MapPanel(QWidget):
    """Zones by level; under each zone the overview and one picture per layer."""

    # 200% at first: the screens of these games are only 224-384 pixels wide
    ZOOMS = {"50%": 0.5, "100%": 1.0, "200%": 2.0, "300%": 3.0, "400%": 4.0, N_("Fit to the window"): None}
    FIRST_ZOOM = "200%"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.info = QLabel(tr("Select a game."))
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.zones = QTreeWidget()
        self.zones.setHeaderHidden(True)
        self.zones.setMinimumWidth(230)
        open_on_click(self.zones)
        self.zones.currentItemChanged.connect(lambda *_: self.show_selected())
        splitter.addWidget(self.zones)
        viewer = QWidget()
        viewer_layout = QVBoxLayout(viewer)
        viewer_layout.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        tools.addWidget(QLabel(tr("Zoom")))
        self.zoom = QComboBox()
        for key in self.ZOOMS:
            self.zoom.addItem(tr(key), key)
        self.zoom.setCurrentIndex(self.zoom.findData(self.FIRST_ZOOM))
        self.zoom.currentIndexChanged.connect(lambda *_: self.view.set_factor(self.ZOOMS[self.zoom.currentData()]))
        tools.addWidget(self.zoom)
        self.size_label = QLabel("")
        tools.addWidget(self.size_label, 1)
        self.open_button = QPushButton(tr("Open in the Windows viewer"))
        self.open_button.clicked.connect(self.open_external)
        tools.addWidget(self.open_button)
        viewer_layout.addLayout(tools)
        self.layer_row = QWidget()
        self.layer_boxes: dict[int, QCheckBox] = {}
        self._layer_layout = QHBoxLayout(self.layer_row)
        self._layer_layout.setContentsMargins(0, 0, 0, 0)
        self.layer_row.hide()
        viewer_layout.addWidget(self.layer_row)
        self.view = MapView()
        self.view.set_factor(self.ZOOMS[self.FIRST_ZOOM])
        self.view.zoom_step.connect(self._step_zoom)
        viewer_layout.addWidget(self.view, 1)
        splitter.addWidget(viewer)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([240, 760])
        layout.addWidget(splitter, 1)
        self.current_path: Path | None = None
        self.open_button.setEnabled(False)
        self._maps_dir: Path | None = None
        self._recipes: dict = {}
        self._rotation = 0
        self._whole = QImage()                  # the overview as published
        self._pictures: dict = {}               # layers of the overview shown, as read

    def load(self, maps_dir: Path | None, available: bool = True) -> None:
        """`available`: the game's hardware has maps."""
        self.zones.clear()
        self.view.set_image(QImage())
        self.current_path = None
        self.size_label.setText("")
        self.open_button.setEnabled(False)
        self._set_layer_boxes(None)
        report = load_report(maps_dir)
        self._maps_dir, self._recipes = maps_dir, load_recipes(maps_dir)
        self._rotation = int((report or {}).get("rotation") or 0)
        if report is None:
            self.info.setText(tr("No map for this game (use \"{button}\").").format(button=tr("Rebuild the maps"))
                              if available else tr("For now the maps are available for CPS-1, CPS-2, Neo Geo and Mega Drive games only."))
            return
        zones = report["zones"]
        text = ntr("{n} zone in {folder}", "{n} zones in {folder}", len(zones)).format(n=len(zones), folder=maps_dir)
        if report.get("sessions_without_start"):
            text += " · " + tr("some sessions were captured by an older version: their intro and demo are not "
                               "separated from the levels")
        self.info.setText(text)
        first, folders = None, {}

        def aside() -> list:
            return [folders[name] for name in ASIDE if name in folders]

        for zone in zones:
            parent = self.zones.invisibleRootItem()
            folder = zone.get("folder")
            if folder:
                if folder not in folders:
                    folders[folder] = QTreeWidgetItem([folder])
                parent = folders[folder]
            item = self._zone_item(parent, maps_dir, zone)
            if first is None or (first.parent() in aside() and folder not in ASIDE):
                first = item
        # what is not a level comes last
        names = sorted(folders, key=lambda name: ({"interludes": 1, "attract": 2}.get(name, 0), name))
        self.zones.addTopLevelItems([folders[name] for name in names])
        for name in names:
            folders[name].setExpanded(True)
        if first is not None:
            first.setExpanded(True)
            self.zones.setCurrentItem(first)

    @staticmethod
    def _layer_name(layer: dict) -> str:
        name = {"main": tr("Main layer (scroll {n})"), "foreground": tr("Foreground (scroll {n})")}.get(
            layer["role"], tr("Background (scroll {n})"))
        return name.format(n=layer["layer"])

    @staticmethod
    def _zone_item(parent: QTreeWidgetItem, maps_dir: Path, zone: dict) -> QTreeWidgetItem:
        layers = zone["layers"]
        main = next((layer for layer in layers if layer["main"]), layers[0])
        overview = zone.get("overview")
        item = QTreeWidgetItem(parent, [tr("Zone {n} · {width}x{height}").format(
            n=zone["zone"], width=main["width"], height=main["height"])])
        item.setData(0, Qt.ItemDataRole.UserRole, str(maps_dir / (overview or main)["file"]))
        if overview:
            child = QTreeWidgetItem(item, [tr("All layers (mosaic)") if overview["parallax"] else tr("All layers")])
            child.setData(0, Qt.ItemDataRole.UserRole, str(maps_dir / overview["file"]))
            names = {str(layer["layer"]): MapPanel._layer_name(layer) for layer in reversed(layers)}
            item.setData(0, LAYER_ROLE, names)
            child.setData(0, LAYER_ROLE, names)
            if overview["parallax"]:
                child.setToolTip(0, tr("The layers move at different speeds: a single picture can only be a mosaic of "
                                       "the screens, where a distant background repeats."))
        for layer in layers:
            child = QTreeWidgetItem(item, [MapPanel._layer_name(layer)])
            child.setData(0, Qt.ItemDataRole.UserRole, str(maps_dir / layer["file"]))
            child.setToolTip(0, tr("{width}x{height} pixels, from {screens} screens; tiles that match them: "
                                   "{percent}%").format(width=layer["width"], height=layer["height"],
                                                        screens=layer["screens"],
                                                        percent=layer["tiles_match_percent"]))
        return item

    def _step_zoom(self, step: int) -> None:
        """The next percentage, also from the zoom that fits the window."""
        sizes = {factor: key for key, factor in self.ZOOMS.items() if factor is not None}
        further = [factor for factor in sizes if (factor - self.view.scale) * step > 0]
        if further:
            self.zoom.setCurrentIndex(self.zoom.findData(sizes[min(further) if step > 0 else max(further)]))

    def show_selected(self) -> None:
        item = self.zones.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not value or Path(value) == self.current_path:
            return
        self.current_path = Path(value)
        image = read_image(self.current_path)
        self.view.set_image(image)
        self._whole, self._pictures = image, {}
        self._set_layer_boxes(item.data(0, LAYER_ROLE))
        self.open_button.setEnabled(not image.isNull())
        self.size_label.setText(tr("Cannot open {name}").format(name=self.current_path.name) if image.isNull() else
                                f"{self.current_path.name} · {image.width()}x{image.height()}")

    def _recipe(self) -> dict | None:
        if self._maps_dir is None or self.current_path is None:
            return None
        return self._recipes.get(self.current_path.relative_to(self._maps_dir).as_posix())

    def _set_layer_boxes(self, names: dict | None) -> None:
        """One box per scroll layer of the overview shown; none for a single layer or a map without its recipe."""
        while self._layer_layout.count():
            widget = self._layer_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.layer_boxes = {}
        recipe = self._recipe() if names else None
        layers = list(dict.fromkeys(piece["layer"] for piece in reversed(recipe["pieces"]))) if recipe else []
        if len(layers) > 1:
            self._layer_layout.addWidget(QLabel(tr("Layers")))
            for layer in layers:                # the nearest first
                box = QCheckBox(names.get(str(layer), tr("Scroll {n}").format(n=layer)))
                box.setChecked(True)
                box.toggled.connect(lambda *_: self._show_layers())
                self._layer_layout.addWidget(box)
                self.layer_boxes[layer] = box
            self._layer_layout.addStretch(1)
        self.layer_row.setVisible(bool(self.layer_boxes))

    def _show_layers(self) -> None:
        shown = {layer for layer, box in self.layer_boxes.items() if box.isChecked()}
        recipe, image = self._recipe(), self._whole
        if recipe is not None and len(shown) < len(self.layer_boxes):
            try:
                image = compose_layers(self._maps_dir, recipe, shown, self._rotation, self._pictures)
            except (OSError, ValueError):
                self.size_label.setText(tr("The pictures of the layers are missing: rebuild the maps."))
                return
        self.view.replace_image(image)

    def open_external(self) -> None:
        if self.current_path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current_path)))
