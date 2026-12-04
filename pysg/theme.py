"""Look of the desktop app: a dark theme (default, the colours of the arcadeology.dev website) and a light one.

Both use Qt's Fusion style, which follows the palette everywhere (the native Windows style ignores most of it), plus a
small style sheet for what the palette cannot express: group boxes, tabs, buttons and the coloured status bar.
The status bar takes the property "state" ("" idle, "busy" while a task runs, "error" after a failed task), like the
status bar of VS Code.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from .i18n import N_

DEFAULT_THEME = "dark"
ICONS = Path(__file__).resolve().parent / "icons"
THEME_LABELS = {"dark": N_("Dark"), "light": N_("Light")}


@dataclass(frozen=True)
class Colors:
    window: str        # main background
    base: str          # lists, text fields, tables
    alternate: str     # alternate rows, headers
    panel: str         # buttons, tab bar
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


THEMES = {
    "dark": Colors(
        window="#141829", base="#0d0f1a", alternate="#1a1f35", panel="#20263f", line="#2a3150",
        text="#e6e8f2", muted="#9aa1bd", accent="#ffcc33", selection="#2c5f73", selection_text="#ffffff",
        link="#3ad6c5", status_idle="#1d5f6b", status_busy="#8a6a00", status_error="#a3283a", status_text="#ffffff",
        banner_bg="#3a3000", banner_text="#ffe08a", banner_line="#6b5800", check="check_dark",
    ),
    "light": Colors(
        window="#f3f4f8", base="#ffffff", alternate="#eceef5", panel="#e4e7f0", line="#c9cede",
        text="#1b1f2e", muted="#5f6680", accent="#9a6b00", selection="#bfe3ec", selection_text="#0d0f1a",
        link="#0b7a70", status_idle="#1d6f7d", status_busy="#a07a00", status_error="#b3283d", status_text="#ffffff",
        banner_bg="#fff3cd", banner_text="#664d03", banner_line="#ffe69c", check="check_light",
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
    return f"""
QCheckBox::indicator, QTreeView::indicator, QListView::indicator {{ width: 14px; height: 14px;
    border: 1px solid {c.muted}; border-radius: 3px; background: {c.base}; }}
QCheckBox::indicator:hover, QTreeView::indicator:hover {{ border-color: {c.link}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked {{
    background: {c.link}; border-color: {c.link}; image: url("{check}"); }}
QCheckBox::indicator:disabled {{ border-color: {c.line}; }}
QToolTip {{ color: {c.text}; background: {c.panel}; border: 1px solid {c.line}; padding: 4px; }}
QGroupBox {{ border: 1px solid {c.line}; border-radius: 6px; margin-top: 14px; padding: 8px 6px 6px 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {c.accent}; font-weight: 600; }}
QPushButton {{ background: {c.panel}; border: 1px solid {c.line}; border-radius: 4px; padding: 5px 14px; }}
QPushButton:hover {{ border-color: {c.link}; }}
QPushButton:pressed {{ background: {c.alternate}; }}
QPushButton:disabled {{ color: {c.muted}; background: {c.window}; border-color: {c.alternate}; }}
QLineEdit {{ border: 1px solid {c.line}; border-radius: 4px; padding: 3px 6px; background: {c.base}; }}
QLineEdit:focus {{ border-color: {c.link}; }}
QListWidget, QTreeWidget, QTextEdit, QScrollArea {{ border: 1px solid {c.line}; background: {c.base}; }}
QHeaderView::section {{ background: {c.alternate}; color: {c.muted}; border: none;
    border-right: 1px solid {c.line}; border-bottom: 1px solid {c.line}; padding: 4px 6px; }}
QTabWidget::pane {{ border: 1px solid {c.line}; top: -1px; }}
QTabBar::tab {{ background: {c.window}; color: {c.muted}; border: 1px solid {c.line}; border-bottom: none;
    padding: 6px 16px; margin-right: 2px; border-top: 2px solid transparent; }}
QTabBar::tab:selected {{ background: {c.base}; color: {c.text}; border-top: 2px solid {c.accent}; }}
QTabBar::tab:hover:!selected {{ color: {c.text}; }}
QSplitter::handle {{ background: {c.line}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {c.line}; border-radius: 4px; min-height: 24px; min-width: 24px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {c.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QLabel#settingsBanner {{ background: {c.banner_bg}; color: {c.banner_text}; border: 1px solid {c.banner_line};
    border-radius: 4px; padding: 6px; }}
QStatusBar {{ background: {c.status_idle}; color: {c.status_text}; }}
QStatusBar[state="busy"] {{ background: {c.status_busy}; }}
QStatusBar[state="error"] {{ background: {c.status_error}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c.status_text}; padding: 0 8px; }}
QStatusBar QPushButton {{ background: transparent; color: {c.status_text}; border: 1px solid {c.status_text};
    padding: 1px 10px; }}
QStatusBar QPushButton:hover {{ background: rgba(255, 255, 255, 40); }}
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
    return name


def set_status_state(widget: QWidget, state: str) -> None:
    """Colour of the status bar: "" idle, "busy", "error" (a dynamic property needs a re-polish)."""
    if widget.property("state") == state:
        return
    widget.setProperty("state", state)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
