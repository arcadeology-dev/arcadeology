import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QStatusBar

from pysg.theme import DEFAULT_THEME, ICONS, THEMES, apply_theme, set_status_state, theme_name


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_title_bar_colours_are_windows_colorref_values(self):
        from pysg import theme

        self.assertEqual(theme._colorref("#0b0d16"), 0x160d0b)      # 0x00BBGGRR
        self.assertEqual(theme._colorref("#ffffff"), 0xffffff)

    def test_title_bar_painting_never_fails(self):
        from PySide6.QtWidgets import QWidget

        from pysg import theme

        widget = QWidget()
        # offscreen (tests) or older Windows: the system keeps its title bar, the app goes on
        self.assertIsInstance(theme.paint_title_bar(widget, THEMES["dark"], True), bool)
        widget.deleteLater()

    def test_unknown_or_empty_setting_falls_back_to_the_default(self):
        self.assertEqual(theme_name(""), DEFAULT_THEME)
        self.assertEqual(theme_name(None), DEFAULT_THEME)
        self.assertEqual(theme_name("purple"), DEFAULT_THEME)
        self.assertEqual(theme_name("light"), "light")

    def test_apply_sets_palette_and_style_sheet_of_each_theme(self):
        for name, colors in THEMES.items():
            self.assertEqual(apply_theme(self.app, name), name)
            self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), colors.window)
            self.assertIn(colors.status_idle, self.app.styleSheet())
            self.assertTrue((ICONS / f"{colors.check}.svg").is_file())
            self.assertIn(f"background: {colors.primary}", self.app.styleSheet())
            for chip in ("ok", "draft", "none", "family"):
                self.assertIn(f'QLabel[chip="{chip}"]', self.app.styleSheet())
        apply_theme(self.app, DEFAULT_THEME)

    def test_status_bar_state_property(self):
        bar = QStatusBar()
        set_status_state(bar, "busy")
        self.assertEqual(bar.property("state"), "busy")
        set_status_state(bar, "")
        self.assertEqual(bar.property("state"), "")


    def test_activity_icons_take_the_theme_colours(self):
        from pysg.activity_bar import ActivityBar

        bar = ActivityBar()
        for key in ("games", "sessions", "sprites", "audio", "log"):
            bar.add(key, key)
        bar.add("settings", "settings", kind="action")
        for colors in THEMES.values():
            bar.set_colors(colors)
            for button in bar.buttons.values():
                self.assertFalse(button.icon().isNull())
        bar.set_checked("audio", True)
        self.assertEqual(bar.checked_view(), "audio")
        bar.set_checked("audio", False)
        self.assertIsNone(bar.checked_view())


if __name__ == "__main__":
    unittest.main()
