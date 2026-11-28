"""
QThread workers for running API calls off the UI thread.
Includes safe lifetime retention so overlapping refreshes or rapid tab switches
never trigger Qt's 'QThread: Destroyed while thread is still running' crash.
"""

from typing import Any, Callable
from PyQt6.QtCore import QThread, pyqtSignal


# Retain strong references to running workers until Qt finishes tearing them down
_ACTIVE_WORKERS: set["ApiWorker"] = set()


class ApiWorker(QThread):
    """Generic worker that runs a callable in a background thread.

    Signals
    -------
    finished(result)  – emitted with the callable's return value on success.
    error(str)        – emitted with a user-friendly message on failure.
    """

    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        # QThread's built-in finished() (0 args) fires when run() exits completely
        super().finished.connect(self._on_thread_done)

    def start(self, priority: QThread.Priority = QThread.Priority.InheritPriority):
        _ACTIVE_WORKERS.add(self)
        super().start(priority)

    def _on_thread_done(self):
        _ACTIVE_WORKERS.discard(self)
        self.deleteLater()

    def run(self):
        try:
            result = self._fn(*self._args, **self._kwargs)
            if result is None:
                result = {}
            self.finished.emit(result)
        except Exception as exc:
            self.error.emit(str(exc))
