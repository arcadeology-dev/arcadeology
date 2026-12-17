"""Progress of the running job on the app's taskbar button, as browsers do for downloads (Windows' ITaskbarList3,
which Qt 6 no longer wraps). Yellow: the job is slowed down by the power settings; red: it failed, until the user
comes back to the app. Outside Windows, or if Windows refuses, nothing happens."""
from __future__ import annotations

import ctypes
import sys
import uuid

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QApplication, QWidget

from .desktop_notices import app_in_foreground

NONE, BUSY, NORMAL, ERROR, SLOWED = 0, 1, 2, 4, 8       # TBPFLAG
CLSID_TASKBAR_LIST = uuid.UUID("56FDF344-FD6D-11d0-958A-006097C9A090")
IID_TASKBAR_LIST3 = uuid.UUID("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf")
CLSCTX_INPROC_SERVER = 1
HR_INIT, SET_VALUE, SET_STATE = 3, 9, 10    # places in the interface's method table


class _TaskbarList:
    """The few methods of ITaskbarList3 used here. Raises OSError if Windows does not give the interface."""

    def __init__(self) -> None:
        ole32 = ctypes.OleDLL("ole32")                  # a failing HRESULT raises OSError
        guid = ctypes.c_char * 16
        self._object = ctypes.c_void_p()
        try:
            ole32.CoInitialize(None)
        except OSError:
            pass                                        # already initialised in another way (Qt does it)
        ole32.CoCreateInstance(guid.from_buffer_copy(CLSID_TASKBAR_LIST.bytes_le), None, CLSCTX_INPROC_SERVER,
                               guid.from_buffer_copy(IID_TASKBAR_LIST3.bytes_le), ctypes.byref(self._object))
        self._call(HR_INIT)

    def _call(self, method: int, *arguments) -> None:
        table = ctypes.cast(self._object, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        prototype = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(type(one) for one in arguments))
        prototype(table[method])(self._object, *arguments)

    def set_state(self, window: int, state: int) -> None:
        self._call(SET_STATE, ctypes.c_void_p(window), ctypes.c_int(state))

    def set_value(self, window: int, done: int, total: int) -> None:
        self._call(SET_VALUE, ctypes.c_void_p(window), ctypes.c_ulonglong(done), ctypes.c_ulonglong(total))


class TaskbarProgress(QObject):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.window = window
        self._list: _TaskbarList | None = None
        self._unavailable = sys.platform != "win32"
        self.shown = (NONE, 0, 0)
        QApplication.instance().applicationStateChanged.connect(self._application_state_changed)

    def update(self, done: int, total: int, slowed: bool = False) -> None:
        """The running job; total 0 = no percentage known (a bar that runs by itself, which has no colours)."""
        if total <= 0:
            self._show(BUSY)
        else:
            self._show(SLOWED if slowed else NORMAL, done, total)

    def fail(self) -> None:
        if app_in_foreground():
            self._show(NONE)
        else:
            self._show(ERROR, 1, 1)

    def job_closed(self) -> None:
        """The job is over: the bar goes, unless it is telling about a failure."""
        if self.shown[0] != ERROR:
            self._show(NONE)

    def _show(self, state: int, done: int = 0, total: int = 0) -> None:
        if (state, done, total) == self.shown or self._unavailable:
            return
        if not self.window.isVisible():                 # no taskbar button (a minimised window is visible for Qt)
            return
        try:
            if self._list is None:
                self._list = _TaskbarList()
            window = int(self.window.winId())
            if state != self.shown[0]:
                self._list.set_state(window, state)
            if total:
                self._list.set_value(window, done, total)
        except (OSError, AttributeError, ValueError):
            self._unavailable = True                    # only decoration: the job goes on without it
            return
        self.shown = (state, done, total)

    def _application_state_changed(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive and self.shown[0] == ERROR:
            self._show(NONE)
