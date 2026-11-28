"""
QThread workers for running API calls off the UI thread.
All errors are caught and forwarded as user-friendly strings.
"""

from PyQt6.QtCore import QThread, pyqtSignal
from typing import Callable, Any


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

    def run(self):
        try:
            result = self._fn(*self._args, **self._kwargs)
            if result is None:
                result = {}
            self.finished.emit(result)
        except Exception as exc:
            self.error.emit(str(exc))
