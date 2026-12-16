"""Look of the desktop app: a dark theme (default, the colours of the arcadeology.dev website) and a light one.

Both use Qt's Fusion style, which follows the palette everywhere (the native Windows style ignores most of it), plus a
style sheet for what the palette cannot express: group boxes, tabs, buttons, the activity bar and side panel, the
chips of the game card, the main action button (property primary=true) and the coloured status bar. The light theme
follows the pictures of the app on arcadeology.dev.
The status bar takes the property "state" ("" idle, "busy" while a task runs, "error" after a failed task), like the
status bar of VS Code.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from .i18n import N_

DEFAULT_THEME = "dark"
ICONS = Path(__file__).resolve().parent / "icons"
THEME_LABELS = {"dark": N_("Dark"), "light": N_("Light")}


@dataclass(frozen=True)
class Colors:
    window: str        # main background (game card, tables)
    base: str          # lists, text fields, tables
    alternate: str     # alternate rows, headers
    panel: str         # buttons
    line: str          # borders and separators
    text: str
    muted: str         # secondary and disabled text
    accent: str        # group titles, selected tab marker
    selection: str
    selection_text: str
    link: str
    status_idle: str
    status_busy: str
    status_error: str
    status_text: str
    banner_bg: str
    banner_text: str
    banner_line: str
    check: str         # tick of a checked box (pysg/icons/<check>.svg) drawn on the link colour
    side: str          # side panel (game list)
    activity: str      # activity bar
    activity_icon: str
    activity_active: str
    primary: str       # main action button
    primary_text: str
    chip_ok: tuple[str, str]       # (background, text) of the "supported" chip
    chip_draft: tuple[str, str]
    chip_none: tuple[str, str]
    chip_family: tuple[str, str]
    chip_error: tuple[str, str]


THEMES = {
    "dark": Colors(
        window="#141829", base="#0d0f1a", alternate="#1a1f35", panel="#20263f", line="#2a3150",
        text="#e6e8f2", muted="#9aa1bd", accent="#ffcc33", selection="#2c5f73", selection_text="#ffffff",
        link="#3ad6c5", status_idle="#1d5f6b", status_busy="#8a6a00", status_error="#a3283a", status_text="#ffffff",
        banner_bg="#3a3000", banner_text="#ffe08a", banner_line="#6b5800", check="check_dark",
        side="#10131f", activity="#0b0d16", activity_icon="#6f7799", activity_active="#ffcc33",
        primary="#ffcc33", primary_text="#111111",
        chip_ok=("#173d36", "#6fe3cf"), chip_draft=("#3a3000", "#ffe08a"), chip_none=("#262b40", "#9aa1bd"),
        chip_family=("#3a2030", "#ffb3c1"), chip_error=("#4a1f24", "#ff9aa2"),
    ),
    # the look of the pictures of the app on arcadeology.dev: white, warm greys, orange accent
    "light": Colors(
        window="#ffffff", base="#ffffff", alternate="#faf8f5", panel="#ffffff", line="#e2dbd1",
        text="#1d1b19", muted="#8b847b", accent="#ff5a1f", selection="#ffe8dc", selection_text="#1d1b19",
        link="#13a08a", status_idle="#1d6f7d", status_busy="#a07a00", status_error="#b3283d", status_text="#ffffff",
        banner_bg="#fff1d6", banner_text="#8a5a00", banner_line="#f3d9a6", check="check_light",
        side="#faf8f5", activity="#f1ece4", activity_icon="#8b847b", activity_active="#ff5a1f",
        primary="#1d1b19", primary_text="#ffffff",
        chip_ok=("#e3f5ef", "#0f6e5f"), chip_draft=("#fff1d6", "#8a5a00"), chip_none=("#f2eee8", "#6b655e"),
        chip_family=("#ffe0d3", "#8a2d0c"), chip_error=("#fde4e4", "#a3262e"),
    ),
}


def theme_name(name: object) -> str:
    """A known theme name; anything else (empty setting, old value) is the default."""
    return name if isinstance(name, str) and name in THEMES else DEFAULT_THEME


def palette(colors: Colors) -> QPalette:
    pal = QPalette()
    roles = QPalette.ColorRole
    for role, value in (
        (roles.Window, colors.window), (roles.WindowText, colors.text), (roles.Base, colors.base),
        (roles.AlternateBase, colors.alternate), (roles.ToolTipBase, colors.panel), (roles.ToolTipText, colors.text),
        (roles.PlaceholderText, colors.muted), (roles.Text, colors.text), (roles.Button, colors.panel),
        (roles.ButtonText, colors.text), (roles.BrightText, colors.accent), (roles.Highlight, colors.selection),
        (roles.HighlightedText, colors.selection_text), (roles.Link, colors.link), (roles.LinkVisited, colors.link),
        (roles.Mid, colors.line), (roles.Dark, colors.line), (roles.Shadow, colors.base),
    ):
        pal.setColor(role, QColor(value))
    disabled = QPalette.ColorGroup.Disabled
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        pal.setColor(disabled, role, QColor(colors.muted))
    pal.setColor(disabled, roles.Button, QColor(colors.window))
    return pal


def style_sheet(c: Colors) -> str:
    check = (ICONS / f"{c.check}.svg").as_posix()
    chips = "".join(
        f'QLabel[chip="{kind}"] {{ background: {bg}; color: {fg}; }}\n'
        for kind, (bg, fg) in (("ok", c.chip_ok), ("draft", c.chip_draft), ("none", c.chip_none),
                               ("family", c.chip_family), ("error", c.chip_error))
    )
    return f"""
QCheckBox::indicator, QTreeView::indicator, QListView::indicator {{ width: 14px; height: 14px;
    border: 1px solid {c.muted}; border-radius: 4px; background: {c.base}; }}
QCheckBox::indicator:hover, QTreeView::indicator:hover {{ border-color: {c.link}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked {{
    background: {c.link}; border-color: {c.link}; image: url("{check}"); }}
QCheckBox::indicator:disabled {{ border-color: {c.line}; }}
QToolTip {{ color: {c.text}; background: {c.panel}; border: 1px solid {c.line}; padding: 4px; }}
QGroupBox {{ border: 1px solid {c.line}; border-radius: 10px; margin-top: 16px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {c.accent}; font-weight: 700; }}
QPushButton {{ background: {c.panel}; border: 1px solid {c.line}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {c.link}; }}
QPushButton:pressed {{ background: {c.alternate}; }}
QPushButton:checked {{ background: {c.alternate}; border: 2px solid {c.accent}; padding: 5px 13px; font-weight: 600; }}
QPushButton:disabled {{ color: {c.muted}; background: {c.window}; border-color: {c.alternate}; }}
QPushButton[primary="true"] {{ background: {c.primary}; color: {c.primary_text}; border-color: {c.primary};
    font-weight: 600; }}
QPushButton[primary="true"]:hover {{ border-color: {c.link}; }}
QPushButton[primary="true"]:disabled {{ background: {c.alternate}; color: {c.muted}; border-color: {c.line}; }}
QLineEdit {{ border: 1px solid {c.line}; border-radius: 8px; padding: 4px 8px; background: {c.base}; }}
QLineEdit:focus {{ border-color: {c.accent}; }}
QListWidget, QTreeWidget, QTextEdit, QScrollArea {{ border: 1px solid {c.line}; border-radius: 8px;
    background: {c.base}; }}
QTreeWidget::item {{ padding: 3px 0; }}
QHeaderView::section {{ background: {c.window}; color: {c.muted}; border: none;
    border-bottom: 1px solid {c.line}; padding: 5px 6px; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {c.line}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {c.muted}; border: none; border-bottom: 2px solid transparent;
    padding: 7px 2px; margin-right: 18px; }}
QTabBar::tab:selected {{ color: {c.text}; border-bottom: 2px solid {c.accent}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ color: {c.text}; }}
QSplitter::handle {{ background: {c.line}; }}
QSplitter::handle:horizontal {{ width: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {c.line}; border-radius: 4px; min-height: 24px; min-width: 24px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {c.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QLabel#settingsBanner {{ background: {c.banner_bg}; color: {c.banner_text}; border: 1px solid {c.banner_line};
    border-radius: 8px; padding: 8px; }}
#activityBar {{ background: {c.activity}; }}
QToolButton#activityButton {{ border: none; border-left: 2px solid transparent; border-radius: 0;
    padding: 10px 11px; background: transparent; }}
QToolButton#activityButton[kind="view"]:checked {{ border-left: 2px solid {c.activity_active}; }}
QToolButton#activityButton:disabled {{ background: transparent; }}
#sidePanel {{ background: {c.side}; }}
#sidePanel QListWidget {{ border: none; background: transparent; outline: 0; }}
#sidePanel QListWidget::item {{ padding: 5px 6px; border-radius: 6px; }}
#sidePanel QListWidget::item:selected {{ background: {c.selection}; color: {c.selection_text}; }}
QLabel#sidePanelTitle, QLabel#panelTitle {{ color: {c.muted}; font-weight: 700; }}
#bottomPanel QTextEdit {{ border: none; border-top: 1px solid {c.line}; border-radius: 0; }}
QSplitter::handle:vertical {{ height: 3px; }}
QToolButton#sidePanelButton {{ border: none; border-radius: 6px; padding: 3px; background: transparent; }}
QToolButton#sidePanelButton:hover {{ background: {c.line}; }}
QLabel#gameTitle {{ font-size: 16px; font-weight: 700; }}
QLabel#gameSummary {{ color: {c.muted}; }}
QLabel[chip] {{ border-radius: 6px; padding: 2px 8px; font-weight: 600; }}
{chips}QStatusBar {{ background: {c.status_idle}; color: {c.status_text}; }}
QStatusBar[state="busy"] {{ background: {c.status_busy}; }}
QStatusBar[state="error"] {{ background: {c.status_error}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c.status_text}; padding: 0 8px; }}
QStatusBar QPushButton {{ background: transparent; color: {c.status_text}; border: 1px solid {c.status_text};
    padding: 1px 10px; border-radius: 4px; }}
QStatusBar QPushButton:hover {{ background: rgba(255, 255, 255, 40); }}
QStatusBar QToolButton {{ color: {c.status_text}; border: none; border-radius: 3px; padding: 1px 6px; }}
QStatusBar QToolButton:hover {{ background: rgba(255, 255, 255, 40); }}
QStatusBar QToolButton:checked {{ background: rgba(255, 255, 255, 60); }}
QStatusBar QProgressBar {{ border: none; background: rgba(255, 255, 255, 60); border-radius: 3px; max-height: 6px; }}
QStatusBar QProgressBar::chunk {{ background: {c.status_text}; border-radius: 3px; }}
"""


def apply_theme(app: QApplication, name: object) -> str:
    """Applies the theme to the whole application (also while it runs); returns the name actually used."""
    name = theme_name(name)
    colors = THEMES[name]
    app.setStyle("Fusion")
    app.setPalette(palette(colors))
    app.setStyleSheet(style_sheet(colors))
    _title_bars.colors = colors
    _title_bars.dark = name == "dark"
    if not _title_bars.installed:
        app.installEventFilter(_title_bars)
        _title_bars.installed = True
    for widget in app.topLevelWidgets():
        if widget.isVisible() and widget.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog):
            paint_title_bar(widget, colors, name == "dark")
    return name


# Windows 11 (build 22000 and later) lets an app choose the colours of its title bar (DwmSetWindowAttribute);
# older Windows and other systems keep their own: nothing happens there.
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def _colorref(color: str) -> int:
    value = QColor(color)
    return value.red() | value.green() << 8 | value.blue() << 16


def paint_title_bar(widget: QWidget, colors: Colors, dark: bool) -> bool:
    """Title bar of a window in the colours of the theme: the activity bar's background, the text colour, dark
    window buttons for the dark theme. False where Windows does not allow it."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        hwnd = ctypes.c_void_p(int(widget.winId()))
        dwm = ctypes.windll.dwmapi
        ok = True
        for attribute, value in ((DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark)),
                                 (DWMWA_CAPTION_COLOR, _colorref(colors.activity)),
                                 (DWMWA_TEXT_COLOR, _colorref(colors.text))):
            data = ctypes.c_uint32(value)
            ok = dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data)) == 0 and ok
        return ok
    except (AttributeError, OSError):
        return False


class _TitleBars(QObject):
    """Paints the title bar of every window when it is first shown (main window, dialogs)."""

    def __init__(self):
        super().__init__()
        self.colors: Colors | None = None
        self.dark = False
        self.installed = False

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and self.colors is not None
                and watched.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog)):
            paint_title_bar(watched, self.colors, self.dark)
        return False


_title_bars = _TitleBars()


def set_style_property(widget: QWidget, name: str, value: object) -> None:
    """Sets a dynamic property used by the style sheet (it takes effect only after a re-polish)."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_status_state(widget: QWidget, state: str) -> None:
    """Colour of the status bar: "" idle, "busy", "error"."""
    set_style_property(widget, "state", state)
