import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import unittest
from unittest.mock import patch

from pysg.progress import ProgressReporter, parse_progress


class ProgressLineTests(unittest.TestCase):
    def test_reporter_is_throttled_and_always_reports_the_end(self):
        lines, now = [], [0.0]
        reporter = ProgressReporter(5, "Analisi: frame", interval=1.0, clock=lambda: now[0],
                                    out=lambda text, flush=False: lines.append(text))
        for step in range(5):
            now[0] = step * 0.4
            reporter.advance()
        self.assertEqual(lines, ["@progress 1 5 Analisi: frame", "@progress 4 5 Analisi: frame",
                                 "@progress 5 5 Analisi: frame"])
        self.assertEqual(parse_progress(lines[-1]), (5, 5, "Analisi: frame"))
        self.assertIsNone(parse_progress("Neo Geo: 10 oggetti"))


class AppProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.qt_app = QApplication.instance() or QApplication([])

    def test_run_pysg_runs_a_child_process_and_routes_progress_lines(self):
        import sys

        from pysg import app

        logged, progress, trees = [], [], []
        script = ("print('prima riga'); print('@progress 3 10 Analisi sprite: frame'); "
                  "print('ultima riga')")
        with patch("pysg.app.pysg_command", lambda arguments: [sys.executable, "-c", script]):
            app.MainWindow._run_pysg(["x"], logged.append, lambda *values: progress.append(values), trees.append)
        self.assertEqual([line for line in logged if not line.startswith("> ")], ["prima riga", "ultima riga"])
        self.assertEqual(progress, [(3, 10, "Analisi sprite: frame")])
        self.assertIsNotNone(trees[0])                # cancellable: the process tree was handed to the job
        self.assertIsNone(trees[-1])

    def test_run_pysg_reports_the_child_error_message(self):
        import sys

        from pysg import app

        script = "raise SystemExit('sessione non valida: mancano i dati Neo Geo')"
        with patch("pysg.app.pysg_command", lambda arguments: [sys.executable, "-c", script]):
            with self.assertRaises(RuntimeError) as raised:
                app.MainWindow._run_pysg(["x"], lambda line: None)
        self.assertEqual(str(raised.exception), "sessione non valida: mancano i dati Neo Geo")
        self.assertEqual(app.pysg_command(["neogeo", "s"])[1:], ["-m", "pysg", "neogeo", "s"])

    def test_status_text_shows_elapsed_and_estimated_end(self):
        from pysg import app

        from pysg import power

        with patch.object(app.MainWindow, "scan_roms"), patch.object(app.MainWindow, "_save_settings"):
            window = app.MainWindow()
        mains = patch("pysg.power.power_state", return_value=power.PowerState(on_battery=False, saver=False))
        mains.start()
        self.addCleanup(mains.stop)
        try:
            window.worker = object()          # pretend a job is running
            with patch("pysg.app.time.monotonic", return_value=100.0):
                window._job_started = 100.0
                window._job_progress(0, 1000, "Analisi sprite: frame")
            with patch("pysg.app.time.monotonic", return_value=160.0):
                window._job_progress(250, 1000, "Analisi sprite: frame")
                text = window.job_status_text()
            self.assertEqual(text, "Analisi sprite: frame · 250/1000 (25%) · trascorso 1:00 · fine fase tra 3:00")
            self.assertEqual(window.progress.value(), 250)
            self.assertFalse(window.progress.isTextVisible())     # text only once, in the status bar
            self.assertEqual(window.statusBar().currentMessage(), text)
            self.assertEqual(app.MainWindow._format_duration(3725), "1:02:05")
            # on battery the note appears at the next check (every POWER_CHECK_SECONDS)
            with patch("pysg.power.power_state", return_value=power.PowerState(on_battery=True, saver=False)), \
                    patch("pysg.app.time.monotonic", return_value=170.0):
                self.assertIn("trascorso 1:10 · a batteria: più lento", window.job_status_text())
        finally:
            window.worker = None
            window.close()


if __name__ == "__main__":
    unittest.main()
