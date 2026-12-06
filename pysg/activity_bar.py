"""Activity bar: the narrow column of icons on the left of the main window, as in VS Code.

Icons are the SVG files pysg/icons/activity_<key>.svg drawn with "currentColor"; the bar paints them in the colours
of the theme (muted when off, accent when on) and repaints them when the theme changes.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QButtonGroup, QToolButton, QVBoxLayout, QWidget

from .theme import ICONS, Colors

ICON_SIZE = 24


def svg_icon(name: str, color: str, size: int = ICON_SIZE) -> QPixmap:
    """pysg/icons/<name>.svg rendered in one colour (the file uses currentColor)."""
    text = (ICONS / f"{name}.svg").read_text(encoding="utf-8").replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(text.encode("utf-8")))
    ratio = 2   # sharp also on high-DPI screens
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def app_icon() -> QIcon:
    """The Arcadeology logo (pysg/icons/app.svg, the site's pixel-art logo) for the windows and the taskbar, at the
    sizes Windows asks for. Pixel art: drawn at whole multiples of its 16 px grid, so it stays sharp."""
    renderer = QSvgRenderer(str(ICONS / "app.svg"))
    icon = QIcon()
    for size in (16, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def two_state_icon(name: str, off: str, on: str) -> QIcon:
    icon = QIcon()
    icon.addPixmap(svg_icon(name, off), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(svg_icon(name, on), QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(svg_icon(name, on), QIcon.Mode.Active, QIcon.State.Off)
    return icon


class ActivityBar(QWidget):
    """Buttons added with add(); "views" are exclusive (one checked at a time), "toggles" and "actions" are not.

    triggered(key) is emitted on every click.
    """

    triggered = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("activityBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 4, 0, 4)
        self._layout.setSpacing(2)
        self.buttons: dict[str, QToolButton] = {}
        self._icons: dict[str, str] = {}
        self._views = QButtonGroup(self)
        self._views.setExclusive(True)
        self._colors: tuple[str, str] = ("#888888", "#ffffff")

    def add(self, key: str, tooltip: str, kind: str = "view", icon: str | None = None) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("activityButton")
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setCheckable(kind in ("view", "toggle"))
        button.setProperty("kind", kind)   # only views get the marker of the style sheet
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if kind == "view":
            self._views.addButton(button)
        button.clicked.connect(lambda *_: self.triggered.emit(key))
        self._icons[key] = icon or f"activity_{key}"
        self.buttons[key] = button
        self._layout.addWidget(button)
        self._paint(key)
        return button

    def add_stretch(self) -> None:
        self._layout.addStretch(1)

    def set_checked(self, key: str, checked: bool) -> None:
        button = self.buttons[key]
        if button in self._views.buttons() and not checked:
            # an exclusive group cannot uncheck its last button directly
            self._views.setExclusive(False)
            button.setChecked(False)
            self._views.setExclusive(True)
        else:
            button.setChecked(checked)

    def checked_view(self) -> str | None:
        for key, button in self.buttons.items():
            if button in self._views.buttons() and button.isChecked():
                return key
        return None

    def set_colors(self, colors: Colors) -> None:
        self._colors = (colors.activity_icon, colors.activity_active)
        for key in self.buttons:
            self._paint(key)

    def _paint(self, key: str) -> None:
        self.buttons[key].setIcon(two_state_icon(self._icons[key], *self._colors))
