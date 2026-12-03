import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from pysg import i18n, i18n_tools


class TranslationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QApplication.instance() or QApplication([])

    def tearDown(self):
        i18n.setup("it")

    def test_every_text_of_the_code_is_translated(self):
        # a text added with tr() / ntr() / N_() needs its Italian translation (python -m pysg.i18n_tools update)
        self.assertEqual(i18n_tools.check(), [])

    def test_languages_and_plurals(self):
        self.assertEqual(set(i18n.available_languages()), {"en", "it"})
        self.assertEqual(i18n.tr("Ready"), "Pronto")
        self.assertEqual(i18n.ntr("{n} ROM set found", "{n} ROM sets found", 1).format(n=1), "1 set ROM trovato")
        self.assertEqual(i18n.ntr("{n} ROM set found", "{n} ROM sets found", 3).format(n=3), "3 set ROM trovati")
        self.assertEqual(i18n.setup("en"), "en")
        self.assertEqual(i18n.tr("Ready"), "Ready")
        self.assertEqual(os.environ[i18n.ENV], "en")                      # child processes follow
        self.assertEqual(i18n.setup("xx"), "en")                          # unknown language: English
        self.assertEqual(i18n.N_("Fit to width"), "Fit to width")         # marked, not translated

    def test_po_round_trip_and_compile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            po, mo = Path(temp_dir) / "x.po", Path(temp_dir) / "x.mo"
            entries = {
                "Two\nlines \"quoted\"": i18n_tools.Entry("Two\nlines \"quoted\"", None, ["Due\nrighe \"citate\""]),
                "{n} file": i18n_tools.Entry("{n} file", "{n} files", ["{n} file", "{n} file"]),
                "untranslated": i18n_tools.Entry("untranslated", None, [""]),
            }
            i18n_tools.write_po(po, i18n_tools.default_header("it"), entries)
            header, read = i18n_tools.read_po(po)
            self.assertIn("Plural-Forms", header)
            self.assertEqual(read["Two\nlines \"quoted\""].msgstr, ["Due\nrighe \"citate\""])
            self.assertEqual(read["{n} file"].plural, "{n} files")
            self.assertEqual(i18n_tools.compile_po(po, mo), 2)              # the untranslated text is left out
            import gettext

            with mo.open("rb") as handle:
                catalog = gettext.GNUTranslations(handle)
            self.assertEqual(catalog.gettext("Two\nlines \"quoted\""), "Due\nrighe \"citate\"")
            self.assertEqual(catalog.gettext("untranslated"), "untranslated")

    def test_main_window_in_english(self):
        from pysg import app

        i18n.setup("en")
        with patch.object(app.MainWindow, "scan_roms"), patch.object(app.MainWindow, "_save_settings"):
            window = app.MainWindow()
            try:
                self.assertEqual(window.audio_button.text(), "Extract audio")
                self.assertEqual(window.result_tabs.tabText(0), "Sessions")
                self.assertEqual(window.sessions.headerItem().text(0), "Session")
                self.assertEqual(window.language.itemText(0), "Windows language")
                self.assertGreaterEqual(window.language.findData("it"), 1)
            finally:
                window.close()


if __name__ == "__main__":
    unittest.main()
