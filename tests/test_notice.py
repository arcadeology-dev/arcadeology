import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog

from pysg import app, notice


class NoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.settings = QSettings(*app.SETTINGS_SCOPE)
        self.settings.remove(notice.ACCEPTED_KEY)
        self.settings.remove(notice.CHECK_UPDATES_KEY)

    def tearDown(self) -> None:
        self.settings.remove(notice.ACCEPTED_KEY)
        self.settings.remove(notice.CHECK_UPDATES_KEY)

    def test_texts_exist_in_every_interface_language(self) -> None:
        from pysg import i18n

        for language in i18n.available_languages():
            path = notice.TEXTS / f"notice.{language}.md"
            self.assertTrue(path.is_file(), path)
            text = path.read_text(encoding="utf-8")
            self.assertIn("licensing@arcadeology.dev", text)
            self.assertIn("PolyForm Noncommercial", text)
            self.assertEqual(text.count("\n### "), 6, path)     # same six points in every language

    def test_notice_in_the_interface_language(self) -> None:
        self.assertIn("Prima di cominciare", notice.notice_text())
        self.assertIn("Before you start", notice.notice_text("en"))
        self.assertIn("Before you start", notice.notice_text("xx"))   # no translation: the English text

    def test_continue_only_after_accepting_and_choice_saved(self) -> None:
        self.assertFalse(notice.notice_accepted(self.settings))
        self.assertTrue(notice.updates_enabled(self.settings))          # default: on
        dialog = notice.NoticeDialog(self.settings)
        self.assertFalse(dialog.continue_button.isEnabled())
        dialog.accept()                                                  # not accepted yet: nothing happens
        self.assertFalse(notice.notice_accepted(self.settings))
        dialog.accept_box.setChecked(True)
        self.assertTrue(dialog.continue_button.isEnabled())
        dialog.updates_box.setChecked(False)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertTrue(notice.notice_accepted(self.settings))
        self.assertFalse(notice.updates_enabled(self.settings))

    def test_a_new_version_of_the_text_is_shown_again(self) -> None:
        self.settings.setValue(notice.ACCEPTED_KEY, notice.NOTICE_VERSION - 1)
        self.assertFalse(notice.notice_accepted(self.settings))
        self.settings.setValue(notice.ACCEPTED_KEY, notice.NOTICE_VERSION)
        self.assertTrue(notice.notice_accepted(self.settings))
        self.assertTrue(notice.ensure_notice_accepted(self.settings))   # accepted: no dialog

    def test_quit_does_not_accept(self) -> None:
        dialog = notice.NoticeDialog(self.settings)
        dialog.reject()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(notice.notice_accepted(self.settings))

    def test_read_only_from_settings(self) -> None:
        dialog = notice.NoticeDialog(self.settings, read_only=True)
        self.assertIsNone(dialog.continue_button)
        self.assertFalse(dialog.accept_box.isVisibleTo(dialog))


if __name__ == "__main__":
    unittest.main()
