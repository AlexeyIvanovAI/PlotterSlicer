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


if __name__ == "__main__":
    unittest.main()
