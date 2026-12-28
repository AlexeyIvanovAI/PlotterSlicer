# @author Alexey Ivanov
"""Unit tests for serial worker resilience, canvas GL fallback, and crash logging."""

import errno
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import serial
from PySide6.QtWidgets import QApplication

from src.core.crash_logger import CrashLogger, default_crash_log_path, format_exception_record
from src.hardware.streamer import GCodeStreamer
from src.ui.bed_canvas import BedCanvas

_APP = QApplication.instance() or QApplication([])


class _FlakyFakeTransport:
    """Fake serial transport that injects transient errors before returning ok."""

    def __init__(self, fail_write_once: bool = False, fail_read_eintr: bool = False, hard_fail: bool = False):
        self.is_open         = True
        self.fail_write_once = fail_write_once
        self.fail_read_eintr = fail_read_eintr
        self.hard_fail       = hard_fail
        self.commands        = []
        self._writes         = 0
        self._reads          = 0

    def write(self, data: bytes) -> int:
        self._writes += 1
        if self.hard_fail and self._writes >= 2:
            raise serial.SerialException("USB device disconnected")
        if self.fail_write_once and self._writes == 2:
            self.fail_write_once = False
            raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
        self.commands.append(data.decode("ascii", errors="ignore").strip())
        return len(data)

    def flush(self) -> None:
        return

    def readline(self) -> bytes:
        self._reads += 1
        if self.fail_read_eintr and self._reads == 2:
            self.fail_read_eintr = False
            raise OSError(errno.EINTR, "Interrupted system call")
        if self._reads == 3:
            raise TimeoutError("Brief CPU spike timeout")
        return b"ok\n"

    def close(self) -> None:
        self.is_open = False


class TestSerialWorkerResilience(unittest.TestCase):
    def test_transient_timeout_and_eintr_do_not_crash_stream(self):
        lines    = [f"G1 X{i}.0 Y{i}.0 F1500" for i in range(5)]
        streamer = GCodeStreamer("FAKE_PORT", 115200, lines, z_draw_mm=0.0, z_travel_mm=5.0)
        fake_ser = _FlakyFakeTransport(fail_write_once=True, fail_read_eintr=True)

        states   = []
        failures = []
        finished = []
        streamer.state_changed.connect(states.append)
        streamer.failed.connect(failures.append)
        streamer.finished_ok.connect(lambda: finished.append(True))

        with patch.object(streamer, "_open_transport", return_value=(fake_ser, True)):
            streamer.run()

        self.assertEqual(failures, [])
        self.assertEqual(finished, [True])
        self.assertEqual(states[-1], "finished")
        self.assertFalse(fake_ser.is_open)

    def test_persistent_serial_error_transitions_cleanly_to_error(self):
        lines    = ["G1 X10 Y10 F1500", "G1 X20 Y20 F1500"]
        streamer = GCodeStreamer("FAKE_PORT", 115200, lines, z_draw_mm=0.0, z_travel_mm=5.0)
        fake_ser = _FlakyFakeTransport(hard_fail=True)

        states   = []
        failures = []
        streamer.state_changed.connect(states.append)
        streamer.failed.connect(failures.append)

        with patch.object(streamer, "_open_transport", return_value=(fake_ser, True)):
            streamer.run()

        self.assertEqual(states[-1], "error")
        self.assertEqual(len(failures), 1)
        self.assertFalse(fake_ser.is_open)

    def test_progress_signals_are_throttled(self):
        lines    = [f"G1 X{i} Y0 F1500" for i in range(250)]
        streamer = GCodeStreamer("FAKE_PORT", 115200, lines, z_draw_mm=0.0, z_travel_mm=5.0)
        fake_ser = _FlakyFakeTransport()

        progress_events = []
        streamer.progress_changed.connect(lambda cur, tot: progress_events.append((cur, tot)))

        with patch.object(streamer, "_open_transport", return_value=(fake_ser, True)):
            streamer.run()

        self.assertGreaterEqual(len(progress_events), 2)
        self.assertLess(len(progress_events), 50)
        self.assertEqual(progress_events[-1], (250, 250))


class TestCrashLogger(unittest.TestCase):
    def test_default_path_and_exception_formatting(self):
        p = default_crash_log_path()
        self.assertEqual(p.name, "crash.log")
        self.assertEqual(p.parent.name, "PlotterSlicer")

        try:
            raise ValueError("sample fault")
        except ValueError:
            exc_type, exc_val, exc_tb = sys.exc_info()
            text = format_exception_record(exc_type, exc_val, exc_tb, source="test")

        self.assertIn("[test] ValueError: sample fault", text)
        self.assertIn("Traceback (most recent call last):", text)

    def test_install_log_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "crash.log"
            logger   = CrashLogger(log_path=log_file)
            ui_msgs  = []
            logger.install()
            logger.set_ui_callback(ui_msgs.append)
            try:
                try:
                    raise RuntimeError("boom")
                except RuntimeError:
                    exc_type, exc_val, exc_tb = sys.exc_info()
                    logger._on_sys_exception(exc_type, exc_val, exc_tb)
            finally:
                logger.uninstall()

            content = log_file.read_text(encoding="utf-8")
            self.assertIn("PlotterSlicer started at", content)
            self.assertIn("RuntimeError: boom", content)
            self.assertEqual(ui_msgs, ["Uncaught error: RuntimeError: boom"])


class TestBedCanvasPlottingFallback(unittest.TestCase):
    def test_plotting_active_forces_software_viewport(self):
        canvas = BedCanvas()
        canvas.set_opengl_enabled(True)
        canvas.set_plotting_active(True)
        self.assertFalse(canvas._gl_enabled)
        self.assertTrue(canvas._desired_opengl)
        canvas.set_plotting_active(False)


if __name__ == "__main__":
    unittest.main()
