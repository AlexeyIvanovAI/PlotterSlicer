# @author Alexey Ivanov
"""Unit tests for persistent plot checkpointing, resume preamble, and non-modal error handling."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

from src.core.gcode import MARKER_INITIAL_Z
from src.core.plot_checkpoint import PlotCheckpointManager, build_resume_gcode
from src.ui.main_window import MainWindow


def _qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    return app if app is not None else QApplication([])


class TestPlotCheckpoint(unittest.TestCase):
    def _sample_gcode(self) -> list:
        return [
            "G21",
            "G90",
            "G1 Z4.00 F300",
            "G0 X10.000 Y20.000 F5000",
            "G1 Z1.40 F300",
            "G1 X30.000 Y20.000 F2500",
            "G1 X30.000 Y40.000 F2500",
            "G1 Z4.00 F300",
            "G0 X50.000 Y60.000 F5000",
            "G1 Z1.40 F300",
            "G1 X80.000 Y60.000 F2500",
            "G1 X80.000 Y90.000 F2500",
            "G1 Z4.00 F300",
        ]

    def test_throttled_ack_and_immediate_interrupt_flush(self) -> None:
        lines = self._sample_gcode()
        with tempfile.TemporaryDirectory() as tmp:
            mgr = PlotCheckpointManager(base_dir=Path(tmp), flush_every_lines=50, flush_interval_sec=60.0)
            mgr.start_job("YaniNeko5Svg.svg", lines, z_draw_mm=1.4, z_travel_mm=4.0, feed_z=300)
            self.assertTrue(mgr.job_path.is_file())
            self.assertTrue(mgr.checkpoint_path.is_file())

            # Ack up to line 10 (mid-second-stroke) without hitting the 50-line throttle.
            for idx in range(11):
                mgr.record_ack(idx, lines[idx])
            disk_before = mgr.checkpoint_path.read_text(encoding="ascii")
            self.assertIn('"last_acked_line": -1', disk_before)

            mgr.mark_interrupted("Timeout (25s) waiting for ok")
            loaded = mgr.load_interrupted()
            self.assertIsNotNone(loaded)
            cp, loaded_lines = loaded
            self.assertEqual(loaded_lines, lines)
            self.assertEqual(cp.source_name, "YaniNeko5Svg.svg")
            self.assertEqual(cp.status, "interrupted")
            self.assertEqual(cp.last_acked_line, 10)
            # Last pen-up travel before second stroke is line 8 (G0 X50.000 Y60.000).
            self.assertEqual(cp.last_safe_stroke_line, 8)
            self.assertEqual(cp.units, "G21")
            self.assertEqual(cp.positioning, "G90")
            self.assertAlmostEqual(cp.pen_up_z, 4.0)
            self.assertAlmostEqual(cp.pen_down_z, 1.4)

    def test_resume_preamble_and_no_duplicate_strokes(self) -> None:
        lines = self._sample_gcode()
        with tempfile.TemporaryDirectory() as tmp:
            mgr = PlotCheckpointManager(base_dir=Path(tmp))
            mgr.start_job("YaniNeko5Svg.svg", lines, z_draw_mm=1.4, z_travel_mm=4.0, feed_z=300)
            for idx in range(11):
                mgr.record_ack(idx, lines[idx])
            mgr.mark_interrupted("Reset")
            cp, saved_lines = mgr.load_interrupted()

        resume_lines, resume_idx = build_resume_gcode(cp, saved_lines, confirm_z=False)
        self.assertEqual(resume_idx, 8)
        self.assertIn("G1 Z4.00 F300", resume_lines[:5])
        self.assertIn("G28 X Y", resume_lines[:6])
        self.assertIn("G0 X50.000 Y60.000 F5000", resume_lines[:7])
        self.assertNotIn(MARKER_INITIAL_Z, resume_lines)
        # First stroke (X10..30) must NOT be replayed; second stroke must be present.
        self.assertNotIn("G1 X30.000 Y20.000 F2500", resume_lines)
        self.assertIn("G1 X80.000 Y60.000 F2500", resume_lines)

        resume_z, _ = build_resume_gcode(cp, saved_lines, confirm_z=True)
        self.assertIn(MARKER_INITIAL_Z, resume_z)

    def test_connection_error_uses_non_modal_banner_without_qmessagebox(self) -> None:
        _qt_app()
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow()
            win.checkpoint_mgr = PlotCheckpointManager(base_dir=Path(tmp))
            win.checkpoint_mgr.start_job("test.gcode", self._sample_gcode())
            win.checkpoint_mgr.mark_interrupted("Timeout (25s) waiting for ok")

            with patch.object(QMessageBox, "warning", side_effect=AssertionError("QMessageBox.warning called")), \
                 patch.object(QMessageBox, "critical", side_effect=AssertionError("QMessageBox.critical called")), \
                 patch.object(win, "activateWindow", side_effect=AssertionError("activateWindow called")), \
                 patch.object(win, "raise_", side_effect=AssertionError("raise_ called")):
                win._on_plot_failed("Timeout (25s) waiting for ok")

            self.assertFalse(win.error_banner.isHidden())
            self.assertFalse(win.btn_banner_resume.isHidden())
            self.assertIn("Timeout", win.error_banner_label.text())
            win.close()


@unittest.skip("SD card workflow disabled for now")
class TestSdUploadAndControls(unittest.TestCase):
    def test_sanitize_8_3_and_strip_comments_for_m28_m29(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.sd_card import prepare_sd_upload_lines, sanitize_8_3_filename
        from src.hardware.streamer import GCodeStreamer

        self.assertEqual(sanitize_8_3_filename("/tmp/YaniNeko5Svg.svg"), "YANINEKO.GCO")
        self.assertEqual(sanitize_8_3_filename("my-plot file!.gcode"), "MYPLOTFI.GCO")
        self.assertEqual(sanitize_8_3_filename(""), "PLOT01.GCO")

        raw = [
            "; header comment",
            "",
            ";;PLOTTER_INITIAL_Z_PAUSE;;",
            "G21 ; mm",
            "G1 X10 Y10 F2500 ; move",
        ]
        stripped = prepare_sd_upload_lines(raw)
        self.assertEqual(stripped, ["G21", "G1 X10 Y10 F2500"])

        from src.hardware.sd_card import format_marlin_checksum_line

        gs = GCodeStreamer(
            "/dev/ttyUSB0", 115200, raw, 1.4, 4.0, mode="sd_print", sd_filename="YANINEKO.GCO"
        )
        sent = []
        replies = iter([
            b"ok\n",
            b"Writing to file: YANINEKO.GCO\n",
            b"ok\n",
            b"ok\n",
            b"ok\n",
            b"ok\n",
            b"Done saving file.\n",
            b"ok\n",
            b"File opened: YANINEKO.GCO Size: 42\n",
            b"ok\n",
            b"ok\n",
            b"Not SD printing\n",
            b"ok\n",
        ])
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
        fake_ser.readline.side_effect = lambda: next(replies, b"ok\n")
        gs._ser = fake_ser

        gs._run_sd_print()
        self.assertEqual(
            sent,
            [
                "M21",
                "M28 YANINEKO.GCO",
                format_marlin_checksum_line(0, "M110 N0"),
                format_marlin_checksum_line(1, "G21"),
                format_marlin_checksum_line(2, "G1 X10 Y10 F2500"),
                "M29",
                "M23 YANINEKO.GCO",
                "M24",
                "M27",
            ],
        )

    def test_m28_open_failed_or_plain_ok_aborts_without_sending_gcode(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.streamer import GCodeStreamer

        for bad_m28 in ([b"ok\n", b"open failed, File: PLOT01.GCO.\n", b"ok\n"], [b"ok\n", b"ok\n"]):
            gs = GCodeStreamer(
                "/dev/ttyUSB0", 115200, ["G21", "G1 X10 Y10 F2500"], 1.4, 4.0, mode="sd_print"
            )
            sent = []
            replies = iter(bad_m28)
            fake_ser = MagicMock()
            fake_ser.is_open = True
            fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
            fake_ser.readline.side_effect = lambda: next(replies, b"ok\n")
            gs._ser = fake_ser

            with self.assertRaises(RuntimeError):
                gs._upload_to_sd()
            self.assertEqual(sent, ["M21", "M28 PLOT01.GCO"])

    def test_m21_sd_init_fail_aborts_with_clear_message(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.streamer import GCodeStreamer

        gs = GCodeStreamer("/dev/ttyUSB0", 115200, ["G21"], 1.4, 4.0, mode="sd_print")
        sent = []
        replies = iter([b"echo:SD init fail\n", b"ok\n"])
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
        fake_ser.readline.side_effect = lambda: next(replies, b"ok\n")
        gs._ser = fake_ser

        with self.assertRaises(RuntimeError) as ctx:
            gs._upload_to_sd()
        self.assertIn("SD card not detected by printer", str(ctx.exception))
        self.assertEqual(sent, ["M21"])

    def test_m21_volume_init_failed_aborts_with_clear_message(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.streamer import GCodeStreamer

        gs = GCodeStreamer("/dev/ttyUSB0", 115200, ["G21"], 1.4, 4.0, mode="sd_print")
        sent = []
        replies = iter([b"warning:volume.init failed\n", b"ok\n"])
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
        fake_ser.readline.side_effect = lambda: next(replies, b"ok\n")
        gs._ser = fake_ser

        with self.assertRaises(RuntimeError) as ctx:
            gs._upload_to_sd()
        self.assertIn("SD card volume init failed", str(ctx.exception))
        self.assertEqual(sent, ["M21"])

    def test_sd_mode_pause_resume_cancel_estop(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.streamer import GCodeStreamer

        gs = GCodeStreamer("/dev/ttyUSB0", 115200, ["G21"], 1.4, 4.0, feed_z=300, mode="sd_print")
        sent = []
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
        fake_ser.readline.return_value = b"ok\n"
        gs._ser = fake_ser

        gs.request_pause()
        gs._service_sd_pending_cmd()
        gs.request_resume()
        gs._service_sd_pending_cmd()
        gs._cancel_sd_print()
        gs.emergency_stop()

        self.assertIn("M25", sent)
        self.assertIn("M24", sent)
        self.assertIn("M524", sent)
        self.assertIn("G1 Z4.00 F300", sent)
        self.assertIn("M112", sent)

    def test_m27_progress_parsing(self) -> None:
        from src.hardware.sd_card import parse_m27_progress

        self.assertEqual(parse_m27_progress("SD printing byte 1234/5678"), (1234, 5678))
        self.assertIsNone(parse_m27_progress("Not SD printing"))
        self.assertIsNone(parse_m27_progress("ok"))

    def test_sd_gcode_minification(self) -> None:
        from src.hardware.sd_card import prepare_sd_upload_lines

        raw = [
            "; comment",
            "G1 X12.3000 Y5.0000 Z-0.0040 F2500.00 ; move 1",
            "G1 X15.6789 Y0.00 F2500 ; redundant feedrate",
            "G0 X20.10 Y30.00 F5000 ; feedrate changed",
            "G0 X22.00 Y31.50 F5000.0 ; redundant again",
        ]
        minified = prepare_sd_upload_lines(raw)
        self.assertEqual(
            minified,
            [
                "G1 X12.3 Y5 Z0 F2500",
                "G1 X15.68 Y0",
                "G0 X20.1 Y30 F5000",
                "G0 X22 Y31.5",
            ],
        )

    def test_sliding_window_pipelining_and_resend_recovery(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.sd_card import format_marlin_checksum_line
        from src.hardware.streamer import GCodeStreamer

        gs = GCodeStreamer(
            "/dev/ttyUSB0",
            115200,
            ["G21", "G90", "G1 X10 Y10 F2500", "G1 X20 Y20"],
            1.4,
            4.0,
            mode="sd_print",
        )
        sent = []
        write_batches = []
        batch = []

        def fake_write(data: bytes) -> None:
            cmd = data.decode("ascii").strip()
            sent.append(cmd)
            batch.append(cmd)

        replies = iter([
            b"ok\n",
            b"Error:Line Number is not Last Line Number+1, Last Line: 1\n",
            b"Resend: 2\n",
            b"ok\n",
            b"ok\n",
            b"ok\n",
            b"ok\n",
        ])

        def fake_readline() -> bytes:
            if batch:
                write_batches.append(list(batch))
                batch.clear()
            return next(replies, b"ok\n")

        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = fake_write
        fake_ser.readline.side_effect = fake_readline
        gs._ser = fake_ser

        packets = [
            format_marlin_checksum_line(i, c)
            for i, c in enumerate(["G21", "G90", "G1 X10 Y10 F2500", "G1 X20 Y20"], start=1)
        ]
        self.assertTrue(gs._stream_sd_window(packets))
        # First write burst should pipeline multiple lines under 96 bytes before reading ok.
        self.assertGreaterEqual(len(write_batches[0]), 3)
        # Line 2 should be resent after Resend: 2.
        self.assertGreaterEqual(sent.count(packets[1]), 2)

    def test_m20_file_list_and_existing_sd_print_skips_m28_m29(self) -> None:
        from unittest.mock import MagicMock
        from src.hardware.sd_card import parse_m20_file_list
        from src.hardware.streamer import GCodeStreamer

        m20_replies = [
            "Begin file list",
            "CHEBUREK.GCO 123456",
            "README.TXT 100",
            "YANINEKO.GCODE 98765",
            "End file list",
            "ok",
        ]
        self.assertEqual(parse_m20_file_list(m20_replies), ["CHEBUREK.GCO", "YANINEKO.GCODE"])

        gs = GCodeStreamer(
            "/dev/ttyUSB0",
            115200,
            [],
            1.4,
            4.0,
            mode="sd_print",
            sd_filename="CHEBUREK.GCO",
            skip_upload=True,
        )
        sent = []
        replies = iter([
            b"echo:SD card ok\n",
            b"ok\n",
            b"File opened: CHEBUREK.GCO Size: 123456\n",
            b"ok\n",
            b"ok\n",
            b"Not SD printing\n",
            b"ok\n",
        ])
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.write.side_effect = lambda data: sent.append(data.decode("ascii").strip())
        fake_ser.readline.side_effect = lambda: next(replies, b"ok\n")
        gs._ser = fake_ser

        gs._run_sd_print()
        self.assertEqual(sent, ["M21", "M23 CHEBUREK.GCO", "M24", "M27"])


if __name__ == "__main__":
    unittest.main()
