import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from pysg.app import JobThread, MainWindow, run_process


@unittest.skipUnless(os.name == "nt", "Windows Job Objects are required")
class AppCloseTests(unittest.TestCase):
    def test_closing_window_cancels_worker_and_terminates_process_tree(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        qt_app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent_pid_file = root / "parent.pid"
            child_pid_file = root / "child.pid"
            script = """
import os
import pathlib
import subprocess
import sys
import time

pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
pathlib.Path(sys.argv[2]).write_text(str(child.pid))
time.sleep(60)
"""

            def operation(log, _progress, process_tree_changed):
                run_process(
                    [
                        sys.executable,
                        "-c",
                        script,
                        str(parent_pid_file),
                        str(child_pid_file),
                    ],
                    root,
                    log,
                    process_tree_changed=process_tree_changed,
                )

            worker = JobThread(operation)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            kernel32.WaitForSingleObject.restype = ctypes.c_ulong
            kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            kernel32.TerminateProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            process_handles = []
            window = None
            try:
                worker.start()
                deadline = time.monotonic() + 5
                while (
                    not parent_pid_file.exists() or not child_pid_file.exists()
                ) and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(parent_pid_file.exists(), "worker process did not start")
                self.assertTrue(child_pid_file.exists(), "worker child process did not start")

                for pid_file in (parent_pid_file, child_pid_file):
                    handle = kernel32.OpenProcess(
                        0x00100000 | 0x0001,
                        False,
                        int(pid_file.read_text(encoding="utf-8")),
                    )
                    self.assertTrue(handle, f"could not open process from {pid_file.name}")
                    process_handles.append(handle)

                with patch.object(MainWindow, "scan_roms"):
                    window = MainWindow()
                window.worker = worker
                window._close_requested = False
                event = QCloseEvent()

                MainWindow.closeEvent(window, event)

                self.assertFalse(event.isAccepted())
                self.assertTrue(window._close_requested)
                self.assertTrue(worker.wait(5000), "worker did not stop after window close")
                self.assertEqual(
                    [kernel32.WaitForSingleObject(handle, 5000) for handle in process_handles],
                    [0, 0],
                )
            finally:
                if worker.isRunning():
                    worker.cancel()
                    worker.wait(5000)
                for handle in process_handles:
                    if kernel32.WaitForSingleObject(handle, 0) != 0:
                        kernel32.TerminateProcess(handle, 1)
                        kernel32.WaitForSingleObject(handle, 5000)
                    kernel32.CloseHandle(handle)
                if window is not None:
                    window.close()
                qt_app.processEvents()


if __name__ == "__main__":
    unittest.main()
