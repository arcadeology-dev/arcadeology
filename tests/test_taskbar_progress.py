import environment  # noqa: F401  (see tests/environment.py)
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from pysg import taskbar_progress as tp


class TaskbarProgressTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.list = patch.object(tp, "_TaskbarList").start().return_value
        self.foreground = patch.object(tp, "app_in_foreground", return_value=False).start()
        self.addCleanup(patch.stopall)
        self.window = QWidget()
        patch.object(self.window, "isVisible", return_value=True).start()
        self.bar = tp.TaskbarProgress(self.window)
        self.bar._unavailable = False

    def states(self):
        return [call[0][1] for call in self.list.set_state.call_args_list]

    def test_progress_of_a_job(self):
        self.bar.update(0, 0)
        self.bar.update(10, 100)
        self.bar.update(10, 100)                    # nothing new: Windows is not asked again
        self.bar.update(20, 100, slowed=True)
        self.bar.job_closed()
        self.assertEqual(self.states(), [tp.BUSY, tp.NORMAL, tp.SLOWED, tp.NONE])
        self.assertEqual([call[0][1:] for call in self.list.set_value.call_args_list], [(10, 100), (20, 100)])

    def test_a_failure_stays_until_the_user_comes_back(self):
        self.bar.update(10, 100)
        self.bar.fail()
        self.bar.job_closed()
        self.assertEqual(self.states(), [tp.NORMAL, tp.ERROR])
        self.bar._application_state_changed(Qt.ApplicationState.ApplicationActive)
        self.assertEqual(self.states()[-1], tp.NONE)
        self.foreground.return_value = True         # the user is looking: the app's message is enough
        self.bar.update(10, 100)
        self.bar.fail()
        self.assertEqual(self.states()[-1], tp.NONE)

    def test_a_refusal_of_windows_does_not_stop_the_job(self):
        self.list.set_state.side_effect = OSError
        self.bar.update(10, 100)
        self.bar.update(20, 100)
        self.assertEqual(self.list.set_state.call_count, 1)


if __name__ == "__main__":
    unittest.main()
