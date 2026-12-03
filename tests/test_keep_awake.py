import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import sys
import unittest
from unittest.mock import patch

from pysg import keep_awake as module


class KeepAwakeTests(unittest.TestCase):
    def test_sets_and_restores_the_execution_state(self):
        calls = []
        with patch.object(module, "_set_state", side_effect=lambda flags: calls.append(flags) or 1):
            with module.keep_awake():
                self.assertEqual(calls, [module.ES_CONTINUOUS | module.ES_SYSTEM_REQUIRED])
        self.assertEqual(calls[-1], module.ES_CONTINUOUS)

    def test_restores_the_state_when_the_job_fails(self):
        calls = []
        with patch.object(module, "_set_state", side_effect=lambda flags: calls.append(flags) or 1):
            with self.assertRaises(RuntimeError):
                with module.keep_awake():
                    raise RuntimeError("job failed")
        self.assertEqual(calls[-1], module.ES_CONTINUOUS)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_call_works_without_administrator_rights(self):
        with module.keep_awake() as active:
            self.assertTrue(active)

    def test_app_jobs_run_inside_keep_awake(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from pysg import app

        entered = []

        class Recorder:
            def __enter__(self):
                entered.append("in")

            def __exit__(self, *exc):
                entered.append("out")
                return False

        with patch.object(app, "keep_awake", lambda: Recorder()):
            job = app.JobThread(lambda log, progress, tree: entered.append("operation"))
            job.run()

        self.assertEqual(entered, ["in", "operation", "out"])


if __name__ == "__main__":
    unittest.main()
