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
        apply_theme(self.app, DEFAULT_THEME)

    def test_status_bar_state_property(self):
        bar = QStatusBar()
        set_status_state(bar, "busy")
        self.assertEqual(bar.property("state"), "busy")
        set_status_state(bar, "")
        self.assertEqual(bar.property("state"), "")


if __name__ == "__main__":
    unittest.main()
