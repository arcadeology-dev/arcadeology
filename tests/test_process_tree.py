import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from pysg.process_tree import CREATE_SUSPENDED, ProcessTree


@unittest.skipUnless(os.name == "nt", "Windows Job Objects are required")
class ProcessTreeTests(unittest.TestCase):
    def test_closing_job_terminates_process_and_descendant(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ready = root / "ready"
            start_child = root / "start_child"
            child_pid_file = root / "child.pid"
            parent_script = """
import pathlib
import subprocess
import sys
import time

ready = pathlib.Path(sys.argv[1])
start = pathlib.Path(sys.argv[2])
child_file = pathlib.Path(sys.argv[3])
ready.write_text("ready")
while not start.exists():
    time.sleep(0.01)
child = subprocess.Popen([sys.executable, "-c", sys.argv[4]])
child_file.write_text(str(child.pid))
time.sleep(60)
"""
            parent = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    parent_script,
                    str(ready),
                    str(start_child),
                    str(child_pid_file),
                    "import time; time.sleep(60)",
                ],
                creationflags=CREATE_SUSPENDED,
            )
            job = ProcessTree()
            child_handle = None
            kernel32 = None
            try:
                job.assign(parent)
                job.resume(parent)
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(ready.exists(), "parent process did not become ready")
                start_child.write_text("start")

                deadline = time.monotonic() + 5
                while not child_pid_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(child_pid_file.exists(), "child process was not started")
                child_pid = int(child_pid_file.read_text(encoding="utf-8"))

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
                kernel32.OpenProcess.restype = ctypes.c_void_p
                kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                kernel32.WaitForSingleObject.restype = ctypes.c_ulong
                kernel32.IsProcessInJob.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_int),
                ]
                kernel32.IsProcessInJob.restype = ctypes.c_int
                kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                kernel32.TerminateProcess.restype = ctypes.c_int
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_int
                child_handle = kernel32.OpenProcess(
                    0x00100000 | 0x0400 | 0x0001,
                    False,
                    child_pid,
                )
                self.assertTrue(child_handle, "could not open child process for wait")
                child_in_job = ctypes.c_int()
                self.assertTrue(
                    kernel32.IsProcessInJob(
                        child_handle,
                        job._handle,
                        ctypes.byref(child_in_job),
                    ),
                    "could not check child process job membership",
                )
                self.assertTrue(child_in_job.value, "child process was not assigned to the job")

                job.close()

                self.assertIsNotNone(parent.wait(timeout=5))
                self.assertEqual(kernel32.WaitForSingleObject(child_handle, 5000), 0)
            finally:
                job.close()
                if child_handle and kernel32 is not None:
                    if kernel32.WaitForSingleObject(child_handle, 0) != 0:
                        kernel32.TerminateProcess(child_handle, 1)
                        kernel32.WaitForSingleObject(child_handle, 5000)
                    kernel32.CloseHandle(child_handle)
                if parent.poll() is None:
                    parent.kill()
                    parent.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
