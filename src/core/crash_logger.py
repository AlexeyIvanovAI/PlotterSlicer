# @author Alexey Ivanov
"""Persistent crash, thread-fault, and Qt message logging."""

import faulthandler
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from typing import Callable, Optional, TextIO

from PySide6.QtCore import QtMsgType, qInstallMessageHandler

_MAX_LOG_BYTES = 1024 * 1024  # 1 MB cap on startup rotation


def default_crash_log_path() -> Path:
    """Return the persistent user-data crash log path."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "PlotterSlicer" / "crash.log"


def format_exception_record(
    exc_type,
    exc_val,
    exc_tb,
    source: str = "main",
) -> str:
    """Format a timestamped exception record with full traceback."""
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
    return f"[{ts}] [{source}] {exc_type.__name__}: {exc_val}\n{tb_text}\n"


class CrashLogger:
    """Manages faulthandler, sys/threading excepthooks, and Qt message logging."""

    def __init__(self, log_path: Optional[Path] = None):
        self.log_path:     Path                       = Path(log_path) if log_path else default_crash_log_path()
        self._file:        Optional[TextIO]           = None
        self._lock:        threading.Lock             = threading.Lock()
        self._ui_callback: Optional[Callable[[str], None]] = None
        self._prev_sys_hook                           = None
        self._prev_thread_hook                        = None
        self._installed:   bool                       = False

    def set_ui_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        self._ui_callback = callback

    def write_line(self, text: str) -> None:
        with self._lock:
            if self._file is None or self._file.closed:
                return
            try:
                self._file.write(text)
                self._file.flush()
            except OSError:
                pass

    def install(self) -> Path:
        if self._installed:
            return self.log_path

        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._rotate_if_oversized()
        self._file = open(self.log_path, "a", encoding="utf-8", buffering=1)

        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        self.write_line(f"=== PlotterSlicer started at {ts} (pid={os.getpid()}) ===\n")

        faulthandler.enable(file=self._file, all_threads=True)

        self._prev_sys_hook    = sys.excepthook
        self._prev_thread_hook = getattr(threading, "excepthook", None)
        sys.excepthook         = self._on_sys_exception
        if hasattr(threading, "excepthook"):
            threading.excepthook = self._on_thread_exception
        qInstallMessageHandler(self._on_qt_message)

        self._installed = True
        return self.log_path

    def uninstall(self) -> None:
        if not self._installed:
            return
        try:
            faulthandler.disable()
        except Exception:
            pass
        if self._prev_sys_hook is not None:
            sys.excepthook = self._prev_sys_hook
        if self._prev_thread_hook is not None and hasattr(threading, "excepthook"):
            threading.excepthook = self._prev_thread_hook
        qInstallMessageHandler(None)

        with self._lock:
            if self._file is not None and not self._file.closed:
                self._file.close()
            self._file = None
        self._installed = False

    def _rotate_if_oversized(self) -> None:
        if not self.log_path.exists():
            return
        try:
            if self.log_path.stat().st_size < _MAX_LOG_BYTES:
                return
            backup = self.log_path.with_suffix(".log.old")
            self.log_path.replace(backup)
        except OSError:
            pass

    def _notify_ui(self, summary: str) -> None:
        cb = self._ui_callback
        if cb is None:
            return
        try:
            cb(summary)
        except Exception:
            pass

    def _on_sys_exception(self, exc_type, exc_val, exc_tb) -> None:
        record = format_exception_record(exc_type, exc_val, exc_tb, source="main")
        self.write_line(record)
        sys.stderr.write(record)
        self._notify_ui(f"Uncaught error: {exc_type.__name__}: {exc_val}")

    def _on_thread_exception(self, args) -> None:
        t_name = args.thread.name if args.thread else "unknown"
        record = format_exception_record(
            args.exc_type, args.exc_value, args.exc_traceback, source=f"thread:{t_name}"
        )
        self.write_line(record)
        sys.stderr.write(record)
        self._notify_ui(f"Thread error ({t_name}): {args.exc_type.__name__}: {args.exc_value}")

    def _on_qt_message(self, msg_type: QtMsgType, context, message: str) -> None:
        if msg_type not in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            return
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        tag = "QtFatal" if msg_type == QtMsgType.QtFatalMsg else "QtCritical"
        line = f"[{ts}] [{tag}] {message}\n"
        self.write_line(line)
        sys.stderr.write(line)
