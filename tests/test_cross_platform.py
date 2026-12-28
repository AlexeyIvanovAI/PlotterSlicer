# @author Alexey Ivanov
"""Unit tests for cross-platform paths, icons, serial guards, and Potrace discovery."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

from src.core import paths
from src.hardware import port_detector, streamer
from src.vision.potrace_vectorizer import find_potrace_binary, potrace_subprocess_kwargs


class TestCrossPlatformPathsAndIcons(unittest.TestCase):
    def test_icon_assets_exist_and_png_is_512(self) -> None:
        png_path  = paths.resource_path("assets/icons/plotterslicer.png")
        ico_path  = paths.resource_path("assets/icons/plotterslicer.ico")
        icns_path = paths.resource_path("assets/icons/plotterslicer.icns")
        self.assertTrue(png_path.is_file())
        self.assertTrue(ico_path.is_file())
        self.assertTrue(icns_path.is_file())

        with Image.open(png_path) as img:
            self.assertEqual(img.size, (512, 512))

    def test_frozen_resource_and_config_paths(self) -> None:
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "_MEIPASS", "/tmp/fake_meipass", create=True):
            self.assertTrue(paths.is_frozen())
            self.assertEqual(
                paths.resource_path("assets/icons/plotterslicer.png"),
                Path("/tmp/fake_meipass/assets/icons/plotterslicer.png"),
            )
            cfg = paths.get_user_config_path()
            self.assertEqual(cfg.name, "user_config.json")
            self.assertEqual(cfg.parent, paths.get_user_data_dir())

    def test_default_port_placeholder_per_os(self) -> None:
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(port_detector.default_port_placeholder(), "COM3")
        with patch.object(sys, "platform", "darwin"):
            self.assertEqual(port_detector.default_port_placeholder(), "/dev/cu.usbserial")
        with patch.object(sys, "platform", "linux"):
            self.assertEqual(port_detector.default_port_placeholder(), "/dev/ttyUSB0")

    def test_streamer_disable_hupcl_noop_without_termios(self) -> None:
        with patch.object(streamer, "termios", None):
            streamer.GCodeStreamer._disable_hupcl(None)

    def test_potrace_helpers_return_valid_types(self) -> None:
        binary = find_potrace_binary()
        self.assertTrue(binary is None or isinstance(binary, str))
        kwargs = potrace_subprocess_kwargs()
        self.assertTrue(kwargs.get("check"))
        self.assertTrue(kwargs.get("capture_output"))

    def test_open_serial_sets_exclusive_and_tiocexcl(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        fake_ser = MagicMock()
        fake_ser.fileno.return_value = 42
        fake_termios = SimpleNamespace(
            TIOCEXCL=0x540C,
            HUPCL=0x0400,
            TCSANOW=0,
            error=OSError,
            tcgetattr=MagicMock(return_value=[0, 0, 0x0400, 0, 0, 0, []]),
            tcsetattr=MagicMock(),
        )
        fake_fcntl = SimpleNamespace(ioctl=MagicMock())

        gs = streamer.GCodeStreamer("/dev/ttyUSB0", 115200, ["G28"], 1.4, 4.0)
        with patch.object(streamer.serial, "Serial", return_value=fake_ser), \
             patch.object(streamer, "termios", fake_termios), \
             patch.object(streamer, "fcntl", fake_fcntl):
            opened = gs._open_serial()

        self.assertIs(opened, fake_ser)
        self.assertTrue(fake_ser.exclusive)
        fake_ser.open.assert_called_once()
        fake_fcntl.ioctl.assert_called_once_with(42, 0x540C)
        fake_termios.tcsetattr.assert_called_once()
        saved_attrs = fake_termios.tcsetattr.call_args[0][2]
        self.assertEqual(saved_attrs[2] & 0x0400, 0)

    def test_reset_banner_detection_aborts_wait(self) -> None:
        from unittest.mock import MagicMock

        for msg in ("start", "echo:Marlin 2.0", "echo:PowerUp", "Grbl 1.1h"):
            self.assertTrue(streamer.is_reset_banner(msg))
        self.assertFalse(streamer.is_reset_banner("ok"))
        self.assertFalse(streamer.is_reset_banner("echo:busy: processing"))

        gs = streamer.GCodeStreamer("/dev/ttyUSB0", 115200, ["G1 X10 Y10"], 1.4, 4.0)
        fake_ser = MagicMock()
        fake_ser.is_open = True
        fake_ser.readline.return_value = b"start\n"
        gs._ser = fake_ser
        logs = []
        gs.log_message.connect(logs.append)

        ok = gs._send_and_wait_ok("G1 X10 Y10", wait_timeout=5.0)
        self.assertFalse(ok)
        self.assertTrue(any("Printer reset detected mid-plot" in m for m in logs))


if __name__ == "__main__":
    unittest.main()
