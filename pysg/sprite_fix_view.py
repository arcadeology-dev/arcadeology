"""Windows of the Sprite tab that correct a wrong sprite: characters merged in one object, missing parts, objects to
leave out (`sprite_fixes`). Pictures are redrawn from the captured session: nothing but tile numbers is saved."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from . import orientation, sprite_fixes
from .boards import capcom_cps2 as cps2
from .boards import sega_megadrive as md
from .boards import snk_neogeo as ng
from .i18n import tr
from .layout import gray_pens
from .megadrive_fixes import index_graphics
from .session import Session

CHARACTER_COLORS = ("#ff5a1f", "#2ec4b6", "#ffd23f", "#9b5de5")
REMOVED_COLOR = "#ff3b5c"
BACKGROUND = QColor("#2b2b33")
TILE = sprite_fixes.TILE


def to_image(argb: np.ndarray) -> QImage:
    data = np.ascontiguousarray(argb.astype(np.uint32))
    return QImage(data.data, data.shape[1], data.shape[0], data.shape[1] * 4, QImage.Format.Format_ARGB32).copy()


class SpriteArt:
    """Draws objects of the index with the graphics and palettes of a captured session (CPS-1 and CPS-2)."""

    TRANSPARENT = cps2.TRANSPARENT
    TILE = TILE

    def __init__(self, session: Session):
        self.session = session
        self.tiles = cps2.decode(session.region(cps2.GFX_REGION), cps2.SPRITE_LAYOUT)

    def tile(self, code: int) -> np.ndarray:
        """The pixels of a tile."""
        return self.tiles[code % len(self.tiles)]

    def pens(self, palette: int | None, color: int) -> np.ndarray:
        """The 16 colours of a colour group."""
        if palette is None or not 0 <= palette < len(self.session.palettes):
            return gray_pens(16)
        base = color * cps2.COLOR_GRANULARITY
        return self.session.palettes[palette][base:base + cps2.COLOR_GRANULARITY]

    def draw(self, tiles, colors, palette: int | None, width: int, height: int,
             out: np.ndarray | None = None) -> np.ndarray:
        """`tiles`: (code, x, y, flips), the first on top; `colors`: colour group of each; palette None = grey."""
        image = np.zeros((height, width), dtype=np.uint32) if out is None else out
        for (code, x, y, flips), color in zip(reversed(tiles), reversed(colors)):
            pixels = self.tile(code)
            if flips & 1:
                pixels = pixels[:, ::-1]
            if flips & 2:
                pixels = pixels[::-1]
            x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + self.TILE, width), min(y + self.TILE, height)
            if x0 >= x1 or y0 >= y1:
                continue
            part = pixels[y0 - y:y1 - y, x0 - x:x1 - x]
            pens = self.pens(palette, color)
            opaque = part != self.TRANSPARENT
            image[y0:y1, x0:x1][opaque] = pens[part[opaque]] | 0xFF000000
        return image


class NeoGeoArt(SpriteArt):
    """The same for the Neo Geo: a palette of the index is a frame, a colour group a palette of that frame."""

    TRANSPARENT = 0

    def __init__(self, session: Session):
        self.session = session
        self.tiles = ng.decode_sprite_tiles(session.region(ng.SPRITE_REGION))
        self.frames = ng.NeoGeoSessionFrames(session)
        self.cache: tuple[int | None, dict] = (None, {})

    def pens(self, palette: int | None, color: int) -> np.ndarray:
        if palette is None or not self.frames.has(palette):
            return gray_pens(16)
        if self.cache[0] != palette:
            self.cache = (palette, {})
        if color not in self.cache[1]:
            rgb = ng.palette_rgb(self.frames.active_palette(palette)[color * 16:color * 16 + 16]).astype(np.uint32)
            self.cache[1][color] = rgb[:, 0] << 16 | rgb[:, 1] << 8 | rgb[:, 2]
        return self.cache[1][color]


class MegaDriveArt(SpriteArt):
    """The same for the Mega Drive: the tiles are in the index, a palette is a frame, a colour group a palette line."""

    TRANSPARENT = 0
    TILE = 8
    MISSING = np.zeros((8, 8), dtype=np.uint8)

    def __init__(self, session: Session, graphics: dict):
        self.session = session
        self.tiles = index_graphics(graphics)
        self.frames = md.MegaDriveSessionFrames(session)

    def tile(self, code: int) -> np.ndarray:
        return self.tiles.get(code, self.MISSING)

    def pens(self, palette: int | None, color: int) -> np.ndarray:
        if palette is None or not self.frames.has(palette):
            return gray_pens(16)
        rgb = md.cram_rgb(self.frames.frame(palette).cram)[color * 16:color * 16 + 16].astype(np.uint32)
        return rgb[:, 0] << 16 | rgb[:, 1] << 8 | rgb[:, 2]


def session_art(session: Session, index: sprite_fixes.SheetIndex | None = None) -> SpriteArt:
    if index is not None and index.family == "megadrive":
        return MegaDriveArt(session, index.graphics)
    return NeoGeoArt(session) if session.has_item(ng.ITEM_VIDEORAM) else SpriteArt(session)


class SessionArt:
    """SpriteArt of the sessions of an index (the last one used is kept); None for a session that is gone."""

    def __init__(self, sessions_dir: Path | None, index: sprite_fixes.SheetIndex | None = None):
        self.sessions_dir, self.index = sessions_dir, index
        self._name: str | None = None
        self._art: SpriteArt | None = None

    def exists(self, name: str) -> bool:
        return self.sessions_dir is not None and (Path(self.sessions_dir) / name / "manifest.json").is_file()

    def __call__(self, name: str) -> SpriteArt | None:
        if name != self._name:
            self._name, self._art = name, None
            if self.exists(name):
                try:
                    self._art = session_art(Session.load(Path(self.sessions_dir) / name), self.index)
                except (OSError, KeyError, TypeError, ValueError):
                    pass
        return self._art


class Scene:
    """One frame of the index: its objects as tiles with their colour groups, in drawing order."""

    def __init__(self, index: sprite_fixes.SheetIndex, record: dict):
        self.record = record
        self.tile = index.tile
        self.palette = record["palette"]
        self.numbers = [item[0] for item in record["objects"]]
        self.tiles, self.colors = [], []
        for number, left, top, color in record["objects"]:
            self.tiles.append([(code, x + left, y + top, flips) for code, x, y, flips in index.tiles(number)])
            self.colors.append([(color + block[0]) & index.color_mask for block in index.objects[number] for _ in block[1:]])

    def box(self, item: int) -> QRect:
        return tiles_rect(self.tiles[item], self.tile)


def tiles_rect(tiles, side: int = TILE) -> QRect:
    left, top = min(tile[1] for tile in tiles), min(tile[2] for tile in tiles)
    return QRect(left, top, max(tile[1] for tile in tiles) - left + side, max(tile[2] for tile in tiles) - top + side)


def turned(picture, degrees: int):
    """A QImage or QPixmap turned clockwise."""
    return picture.transformed(QTransform().rotate(degrees)) if degrees else picture


class Canvas(QWidget):
    """A picture at a whole zoom with outlines over it; reports the pixel under the mouse. The picture is shown turned
    by `rotation` degrees: outlines and reported pixels stay those of the picture given."""

    pressed = Signal(int, int)

    def __init__(self, zoom: int, drag: bool = False, rotation: int = 0):
        super().__init__()
        self.zoom, self.drag, self.rotation = zoom, drag, rotation
        self.size_given = (1, 1)
        self.picture: QImage | None = None
        self.outlines: list[tuple[QRect, QColor, int]] = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_picture(self, picture: QImage, outlines: list) -> None:
        self.size_given = (picture.width(), picture.height())
        self.picture = picture = turned(picture, self.rotation)
        self.outlines = [(self.shown(box), color, width) for box, color, width in outlines]
        self.setFixedSize(picture.width() * self.zoom, picture.height() * self.zoom)
        self.update()

    def shown(self, box: QRect) -> QRect:
        """Where a box of the picture given is shown."""
        return QRect(*orientation.turn_box(box.getRect(), self.size_given, self.rotation))

    def paintEvent(self, _event) -> None:
        if self.picture is None:
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), BACKGROUND)
        painter.drawImage(self.rect(), self.picture)
        for box, color, width in self.outlines:
            painter.setPen(QPen(color, width))
            painter.drawRect(QRect(box.x() * self.zoom + width // 2, box.y() * self.zoom + width // 2,
                                   box.width() * self.zoom - width, box.height() * self.zoom - width))
        painter.end()

    def _report(self, event) -> None:
        x, y = int(event.position().x()) // self.zoom, int(event.position().y()) // self.zoom
        if self.picture is not None and 0 <= x < self.picture.width() and 0 <= y < self.picture.height():
            self.pressed.emit(*orientation.unturn_point(x, y, self.size_given, self.rotation))

    def mousePressEvent(self, event) -> None:
        self._report(event)

    def mouseMoveEvent(self, event) -> None:
        if self.drag:
            self._report(event)


def _opaque(art: SpriteArt, tiles, x: int, y: int) -> bool:
    side = art.TILE
    for code, left, top, flips in tiles:
        if left <= x < left + side and top <= y < top + side:
            column, row = x - left, y - top
            pixel = art.tile(code)[side - 1 - row if flips & 2 else row, side - 1 - column if flips & 1 else column]
            if pixel != art.TRANSPARENT:
                return True
    return False


def pick(art: SpriteArt, pieces: list, x: int, y: int) -> int | None:
    """The piece (list of tiles, the first on top) drawn at pixel x, y, or else one with a tile there."""
    for number, tiles in enumerate(pieces):
        if _opaque(art, tiles, x, y):
            return number
    for number, tiles in enumerate(pieces):
        if any(left <= x < left + art.TILE and top <= y < top + art.TILE for _, left, top, _ in tiles):
            return number
    return None


def _explanation(text: str, width: int) -> QLabel:
    """Wrapped text with room for all its lines at `width` (a dialog does not reserve it by itself)."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setMinimumSize(width, label.heightForWidth(width))
    return label


class PictureArea(QScrollArea):
    """A picture that asks for its whole size but gives way, with scroll bars, where the screen is too small."""

    def __init__(self, picture: QWidget, resizable: bool = False):
        super().__init__()
        self.setWidget(picture)
        self.setWidgetResizable(resizable)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def sizeHint(self) -> QSize:
        frame = 2 * self.frameWidth() + 2
        picture = self.widget().sizeHint() if self.widgetResizable() else self.widget().size()
        return picture + QSize(frame, frame)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 120)


class FixDialog(QDialog):
    """Common part: Save / Cancel, and a size that always keeps them on the screen."""

    PREFERRED = QSize(0, 0)
    DECORATION = 48         # pixels left to the title bar and the borders of the window

    def __init__(self, title: str, parent: QWidget | None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.save_button = self.buttons.button(QDialogButtonBox.StandardButton.Save)

    def fitted_size(self, available: QRect) -> QSize:
        for area in self.findChildren(PictureArea):         # sizes known only now that the pictures are drawn
            if area.widget().layout() is not None:
                area.widget().layout().invalidate()
            area.updateGeometry()
        self.layout().invalidate()
        return self.sizeHint().expandedTo(self.PREFERRED).boundedTo(
            available.size() - QSize(self.DECORATION // 2, self.DECORATION))

    def showEvent(self, event) -> None:
        if event.spontaneous():             # back from the taskbar
            super().showEvent(event)
            return
        available = self.screen().availableGeometry()
        self.resize(self.fitted_size(available))
        super().showEvent(event)
        left = min(self.x(), available.right() - self.width() - self.DECORATION // 4)
        top = min(self.y(), available.bottom() - self.height() - self.DECORATION)
        self.move(max(available.left(), left), max(available.top(), top))


class SplitDialog(FixDialog):
    """Several characters in one object: give each block of the sprite to its character, or leave it out. With `remove`
    the window only asks for the blocks to leave out."""

    REMOVE_BUTTON = len(CHARACTER_COLORS)       # its id: a group gives -1 to the buttons without one

    def __init__(self, index: sprite_fixes.SheetIndex, art: SpriteArt, number: int, parent: QWidget | None = None,
                 remove: bool = False):
        super().__init__(tr("Extra piece") if remove else tr("Merged together"), parent)
        self.art, self.rotation = art, index.rotation
        record = index.frames[index.seen[number][0]]
        self.palette_id = record["palette"]
        color = next(item[3] for item in record["objects"] if item[0] == number)
        self.blocks = [[tuple(tile) for tile in block[1:]] for block in index.objects[number]]
        self.colors = [(color + block[0]) & index.color_mask for block in index.objects[number]]
        self.pose = index.pose(number)
        self.box = tiles_rect(self.pose, art.TILE)
        self.owner = [0] * len(self.blocks)
        # character 2, 3, 4 -> its first block in drawing order
        self.cuts = {} if remove else self.suggested_cuts()
        self.current = sprite_fixes.REMOVED if remove else 1

        layout = QVBoxLayout(self)
        layout.addWidget(_explanation(tr(
            "Click (or drag over) the blocks that do not belong to the sprite: they are left out of it. Where the game "
            "draws the removed piece alone, it keeps its own place in the sheets.") if remove else tr(
            "Choose a character, then click (or drag over) the blocks that belong to it. The bar below divides the "
            "blocks in the order the game draws them: the chosen character takes them from that point on. A "
            "character is usually drawn all at once, so this is often enough."), 640))
        tools = QHBoxLayout()
        self.characters = QButtonGroup(self)
        for character, name in enumerate(CHARACTER_COLORS):
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(name))
            button = QPushButton(QIcon(swatch), tr("Character {n}").format(n=character + 1))
            button.setCheckable(True)
            button.setChecked(character == self.current)
            button.setVisible(not remove)
            self.characters.addButton(button, character)
            tools.addWidget(button)
        swatch = QPixmap(14, 14)
        swatch.fill(QColor(REMOVED_COLOR))
        button = QPushButton(QIcon(swatch), tr("To remove"))
        button.setToolTip(tr("Blocks that belong to none of them: they are left out of the sprite"))
        button.setCheckable(True)
        button.setChecked(remove)
        self.characters.addButton(button, self.REMOVE_BUTTON)
        tools.addWidget(button)
        if remove:
            keep = self.characters.button(0)
            keep.setText(tr("Keep"))
            keep.setVisible(True)
        self.characters.idClicked.connect(self._choose)
        tools.addStretch(1)
        layout.addLayout(tools)

        content = QWidget()
        body = QHBoxLayout(content)
        self.canvas = Canvas(max(2, min(6, 480 // max(self.box.width(), self.box.height()))), drag=True,
                             rotation=self.rotation)
        self.canvas.pressed.connect(self.assign_at)
        body.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignTop)
        previews = QGridLayout()
        self.previews = [QLabel() for _ in CHARACTER_COLORS]
        for place, label in enumerate(self.previews):
            previews.addWidget(label, place // 2, place % 2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        previews.setRowStretch(2, 1)
        previews.setColumnStretch(2, 1)
        body.addLayout(previews, 1)
        self.area = PictureArea(content, resizable=True)
        layout.addWidget(self.area, 1)

        bar = QWidget()
        bar.setVisible(not remove)
        order = QHBoxLayout(bar)
        order.setContentsMargins(0, 0, 0, 0)
        order.addWidget(QLabel(tr("Division in drawing order")))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(self.blocks))
        self.slider.setValue(self.cuts.get(self.current, 0))
        self.slider.valueChanged.connect(self.divide)
        order.addWidget(self.slider, 1)
        layout.addWidget(bar)
        layout.addWidget(self.buttons)
        self._divide()
        self._show()

    def suggested_cuts(self) -> dict[int, int]:
        """A block with a tile that the character already has starts another one: copies of the same enemy."""
        cuts = dict.fromkeys(range(1, len(CHARACTER_COLORS)), len(self.blocks))
        character, codes = 0, set()
        for block, tiles in enumerate(self.blocks):
            # 8x8 tiles repeat inside one character: there only a whole block drawn twice tells
            new = {tile[0] for tile in tiles} if self.art.TILE == TILE else {tuple(tile[0] for tile in tiles)}
            if codes & new:
                if character + 1 == len(CHARACTER_COLORS):
                    break
                character, codes = character + 1, set()
                cuts[character] = block
            codes |= new
        return cuts

    def _divide(self) -> None:
        self.owner = [before if before == sprite_fixes.REMOVED
                      else max((character for character, cut in self.cuts.items() if block >= cut), default=0)
                      for block, before in enumerate(self.owner)]

    def _choose(self, button: int) -> None:
        character = self.current = sprite_fixes.REMOVED if button == self.REMOVE_BUTTON else button
        self.slider.blockSignals(True)
        self.slider.setEnabled(character > 0)
        self.slider.setValue(self.cuts.get(character, 0))
        self.slider.blockSignals(False)

    def divide(self, first: int) -> None:
        """The chosen character takes the blocks from `first` on, up to the next character."""
        if self.current > 0:
            self.cuts[self.current] = first
            self._divide()
            self._show()

    def assign_at(self, x: int, y: int) -> None:
        block = pick(self.art, self.blocks, x, y)
        if block is not None and self.owner[block] != self.current:
            self.owner[block] = self.current
            self._show()

    def _picture(self, blocks) -> QImage:
        tiles = [tile for block in blocks for tile in self.blocks[block]]
        colors = [self.colors[block] for block in blocks for _ in self.blocks[block]]
        return to_image(self.art.draw(tiles, colors, self.palette_id, self.box.width(), self.box.height()))

    def _show(self) -> None:
        removed = [block for block, owner in enumerate(self.owner) if owner == sprite_fixes.REMOVED]
        picture = QImage(self.box.size(), QImage.Format.Format_ARGB32)
        picture.fill(BACKGROUND)
        painter = QPainter(picture)
        if removed:
            painter.setOpacity(0.3)
            painter.drawImage(0, 0, self._picture(removed))
            painter.setOpacity(1)
        painter.drawImage(0, 0, self._picture([block for block in range(len(self.blocks)) if block not in removed]))
        painter.end()
        self.canvas.show_picture(picture, [
            (tiles_rect(tiles, self.art.TILE), QColor(REMOVED_COLOR if owner == sprite_fixes.REMOVED else CHARACTER_COLORS[owner]), 2)
            for tiles, owner in zip(self.blocks, self.owner)])
        for character, label in enumerate(self.previews):
            blocks = [block for block, owner in enumerate(self.owner) if owner == character]
            label.setVisible(bool(blocks))
            if not blocks:
                continue
            picture = QPixmap(self.box.size())
            picture.fill(BACKGROUND)
            painter = QPainter(picture)
            painter.drawImage(0, 0, self._picture(blocks))
            painter.setPen(QPen(QColor(CHARACTER_COLORS[character]), 1))
            painter.drawRect(0, 0, picture.width() - 1, picture.height() - 1)
            painter.end()
            label.setPixmap(turned(picture, self.rotation))
        self.save_button.setEnabled(len(set(self.owner)) > 1)

    def fixes(self) -> list[dict]:
        owner_of = {tile: owner for tiles, owner in zip(self.blocks, self.owner) for tile in tiles}
        return [sprite_fixes.split_fix(self.pose, [owner_of[tile] for tile in self.pose])]


class JoinDialog(FixDialog):
    """Missing parts: moments of the capture where the object was seen, with everything else drawn there."""

    ZOOM = 2
    RESULT_WIDTH = 220
    MARGIN = 16         # pixels around what lies beyond the edge of the screen

    def __init__(self, index: sprite_fixes.SheetIndex, art_of: SessionArt, number: int,
                 parent: QWidget | None = None):
        super().__init__(tr("Missing parts"), parent)
        self.discarded = False
        self.index, self.art_of, self.number = index, art_of, number
        self.records = [index.frames[frame] for frame in index.seen[number]
                        if art_of.exists(index.sessions[index.frames[frame]["session"]])]
        self.chosen: list[int] = []
        # the texts over and under two pictures side by side: never narrower than a lying screen
        text_width = max(index.screen) * self.ZOOM
        layout = QVBoxLayout(self)
        layout.addWidget(_explanation(tr(
            "The sprite is framed in orange in a moment of the capture. Click the pieces that belong to it: they "
            "are joined to it wherever they appear in the same position. A piece that the game never drew in the "
            "captures (for example off the screen) cannot be recovered."), text_width))
        self.canvas = Canvas(self.ZOOM, rotation=index.rotation)
        self.canvas.pressed.connect(self.toggle_at)
        self.view = PictureArea(self.canvas)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        result = PictureArea(self.preview, resizable=True)
        result.setMinimumWidth(self.RESULT_WIDTH)
        column = QVBoxLayout()
        column.addWidget(QLabel(tr("Result:")))
        column.addWidget(result, 1)
        pictures = QHBoxLayout()            # side by side: screens are wide, not high
        pictures.addWidget(self.view, 1)
        pictures.addLayout(column)
        layout.addLayout(pictures, 1)
        self.edge_note = _explanation(tr(
            "In every captured moment this sprite crosses the edge of the screen (white line): the game did not draw "
            "the rest. If no piece completes it, discard it from the sheets."), text_width)
        self.edge_note.setVisible(self._always_cut())
        layout.addWidget(self.edge_note)
        self.discard_button = QPushButton(tr("Discard from the sheets"))
        self.discard_button.setAutoDefault(False)
        self.discard_button.clicked.connect(self._discard)
        self.buttons.addButton(self.discard_button, QDialogButtonBox.ButtonRole.ActionRole)
        tools = QHBoxLayout()
        self.previous = QPushButton(tr("Previous moment"))
        self.previous.clicked.connect(lambda: self.show_moment(self.place - 1))
        self.next = QPushButton(tr("Next moment"))
        self.next.clicked.connect(lambda: self.show_moment(self.place + 1))
        self.moment = QLabel()
        for widget in (self.previous, self.next, self.moment):
            tools.addWidget(widget)
        tools.addStretch(1)
        layout.addLayout(tools)
        layout.addWidget(self.buttons)
        self.show_moment(0)

    def _always_cut(self) -> bool:
        screen = QRect(0, 0, *self.index.screen)
        return bool(self.records) and not any(
            screen.contains(scene.box(scene.numbers.index(self.number)))
            for scene in (Scene(self.index, record) for record in self.records))

    def _discard(self) -> None:
        self.discarded = True
        self.accept()

    def _visible_area(self) -> QRect:
        """The screen, wider where the sprite or the pieces around it go beyond its edges."""
        screen = QRect(0, 0, *self.index.screen)
        near = self.scene.box(self.target)
        around = near.adjusted(-32, -32, 32, 32)
        for item in range(len(self.scene.tiles)):
            if self.scene.box(item).intersects(around):
                near = near.united(self.scene.box(item))
        if screen.contains(near):
            return screen
        margin = self.MARGIN
        return screen.united(near.adjusted(-margin if near.left() < 0 else 0, -margin if near.top() < 0 else 0,
                                           margin if near.right() > screen.right() else 0,
                                           margin if near.bottom() > screen.bottom() else 0))

    def show_moment(self, place: int) -> None:
        self.place = place
        record = self.records[place]
        self.art = self.art_of(self.index.sessions[record["session"]])
        self.scene = Scene(self.index, record)
        self.target = self.scene.numbers.index(self.number)
        self.area = self._visible_area()
        self.chosen = []
        self.previous.setEnabled(place > 0)
        self.next.setEnabled(place < len(self.records) - 1)
        self.moment.setText(tr("{n} of {total} · frame {frame}").format(
            n=place + 1, total=len(self.records), frame=record["frame"]))
        self._show()
        self.center_on_sprite()

    def center_on_sprite(self) -> None:
        """Where the picture does not fit: the part with the sprite."""
        box = self.scene.box(self.target).translated(-self.area.x(), -self.area.y())
        middle = self.canvas.shown(box).center() * self.ZOOM
        self.view.ensureVisible(middle.x(), middle.y(), self.view.viewport().width() // 2,
                                self.view.viewport().height() // 2)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.layout().activate()
        self.center_on_sprite()

    def toggle_at(self, x: int, y: int) -> None:
        item = pick(self.art, self.scene.tiles, x + self.area.x(), y + self.area.y())
        if item is None or item == self.target:
            return
        if item in self.chosen:
            self.chosen.remove(item)
        else:
            self.chosen.append(item)
        self._show()

    def _show(self) -> None:
        width, height = self.area.width(), self.area.height()
        left, top = self.area.x(), self.area.y()
        scene = self.scene

        def box_of(item: int) -> QRect:
            return scene.box(item).translated(-left, -top)

        everything = np.zeros((height, width), dtype=np.uint32)
        for tiles, colors in reversed(list(zip(scene.tiles, scene.colors))):
            self.art.draw([(code, x - left, y - top, flips) for code, x, y, flips in tiles], colors, scene.palette,
                          width, height, everything)
        outlines = [(box_of(item), QColor(150, 150, 170, 130), 1) for item in range(len(scene.tiles))
                    if item != self.target and item not in self.chosen]
        screen = QRect(0, 0, *self.index.screen)
        if self.area != screen:
            outlines.insert(0, (screen.translated(-left, -top), QColor(255, 255, 255, 200), 2))
        outlines += [(box_of(item), QColor(CHARACTER_COLORS[1]), 2) for item in self.chosen]
        outlines.append((box_of(self.target), QColor(CHARACTER_COLORS[0]), 3))
        self.canvas.show_picture(to_image(everything), outlines)

        items = sorted([self.target, *self.chosen])
        placed = [tile for item in items for tile in scene.tiles[item]]
        box = tiles_rect(placed, self.art.TILE)
        picture = self.art.draw([(code, x - box.x(), y - box.y(), flips) for code, x, y, flips in placed],
                                [color for item in items for color in scene.colors[item]], scene.palette,
                                box.width(), box.height())
        self.preview.setPixmap(QPixmap.fromImage(turned(to_image(picture), self.index.rotation)))
        self.save_button.setEnabled(bool(self.chosen))

    def fixes(self) -> list[dict]:
        if self.discarded:
            return [sprite_fixes.discard_fix(self.index.pose(self.number))]
        return sprite_fixes.join_fixes(self.scene.tiles[self.target], [self.scene.tiles[item] for item in self.chosen])


def fix_text(fix: dict) -> str:
    if fix["type"] == sprite_fixes.SPLIT:
        characters = len(set(fix["pieces"]) - {sprite_fixes.REMOVED})
        if characters == 1:
            return tr("Extra piece: removed")
        return tr("Merged together: divided into {n} characters").format(n=characters)
    if fix["type"] == sprite_fixes.JOIN:
        return tr("Missing parts: one piece added")
    return tr("Discarded")


class FixesDialog(FixDialog):
    """The corrections of a game, to remove the wrong ones."""

    PREFERRED = QSize(460, 480)

    def __init__(self, fixes: list[dict], art: SpriteArt | None, parent: QWidget | None = None, can_show=None,
                 rotation: int = 0):
        """`can_show`: whether the result of a correction is in the published sheets; `rotation`: as the sheets."""
        super().__init__(tr("Sprite corrections"), parent)
        self.can_show = can_show or (lambda fix: False)
        self.to_show: dict | None = None        # the correction whose result the user wants to see
        self.remaining = list(fixes)
        self.art, self.rotation = art, rotation
        layout = QVBoxLayout(self)
        layout.addWidget(_explanation(tr(
            "They are applied every time the sheets of this game are generated, in this order. Removing one can "
            "make useless the later ones that start from its result."), 430))
        self.list = QListWidget()
        self.list.setIconSize(QPixmap(72, 72).size())
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        for fix in self.remaining:
            self.list.addItem(QListWidgetItem(self._icon(fix), fix_text(fix)))
        layout.addWidget(self.list, 1)
        self.remove_button = QPushButton(tr("Remove"))
        self.remove_button.setEnabled(False)
        self.remove_button.clicked.connect(self.remove_selected)
        self.show_button = QPushButton(tr("Show in the sheet"))
        self.show_button.setToolTip(tr("Goes to the corrected sprite (it may have moved: the sheet follows the ROM order)"))
        self.show_button.setEnabled(False)
        self.show_button.clicked.connect(self.show_selected)
        self.list.itemSelectionChanged.connect(self._selection_changed)
        self.buttons.addButton(self.show_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.remove_button, QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(self.buttons)

    def _icon(self, fix: dict) -> QIcon:
        if self.art is None:
            return QIcon()
        pose = sprite_fixes.fix_pose(fix)
        box = tiles_rect(pose, self.art.TILE)
        return QIcon(QPixmap.fromImage(turned(to_image(
            self.art.draw(list(pose), [0] * len(pose), None, box.width(), box.height())), self.rotation)))

    def _selection_changed(self) -> None:
        rows = [self.list.row(item) for item in self.list.selectedItems()]
        self.remove_button.setEnabled(bool(rows))
        self.show_button.setEnabled(len(rows) == 1 and self.can_show(self.remaining[rows[0]]))

    def show_selected(self) -> None:
        self.to_show = self.remaining[self.list.row(self.list.selectedItems()[0])]
        self.accept()

    def remove_selected(self) -> None:
        for row in sorted((self.list.row(item) for item in self.list.selectedItems()), reverse=True):
            self.list.takeItem(row)
            del self.remaining[row]
