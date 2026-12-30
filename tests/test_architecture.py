# @author Alexey Ivanov
"""Unit tests for HistoryStack, PatternRegistry, DialectRegistry, and composed settings."""

from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import box

from src.core.config_store import load_user_config, save_config_section
from src.core.gcode import generate_gcode
from src.core.history import HistoryStack
from src.core.plate import BedObject
from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Polyline
from src.slicer.gcode_dialects import (
    DEFAULT_DIALECT_REGISTRY,
    DIALECT_CUSTOM,
    DIALECT_GRBL,
    DIALECT_MARLIN_Z,
)
from src.slicer.patterns import DEFAULT_PATTERN_REGISTRY


class TestHistoryStack(unittest.TestCase):
    def _make_obj(self) -> BedObject:
        lyr = ColourLayer(name="Ink", hex_color="#111111", outlines=[Polyline(points=[(0.0, 0.0), (10.0, 10.0)])])
        return BedObject(
            object_id=1, name="test.png", source_path="test.png", is_raster=True,
            center_x_mm=100.0, center_y_mm=100.0, scale=1.0, raw_layers=[lyr],
        )

    def test_undo_redo_and_image_restore(self) -> None:
        obj = self._make_obj()
        obj.history.push(obj)
        obj.center_x_mm = 125.0
        obj.edited_rgb  = np.full((16, 16, 3), 200, dtype=np.uint8)
        obj.raw_layers[0].hex_color = "#FF0000"

        self.assertTrue(obj.history.undo(obj))
        self.assertAlmostEqual(obj.center_x_mm, 100.0)
        self.assertIsNone(obj.edited_rgb)
        self.assertEqual(obj.raw_layers[0].hex_color, "#111111")

        self.assertTrue(obj.history.redo(obj))
        self.assertAlmostEqual(obj.center_x_mm, 125.0)
        self.assertIsNotNone(obj.edited_rgb)
        self.assertEqual(int(obj.edited_rgb[0, 0, 0]), 200)
        self.assertEqual(obj.raw_layers[0].hex_color, "#FF0000")

    def test_maxlen_cap_and_clear(self) -> None:
        obj = self._make_obj()
        obj.history = HistoryStack(maxlen=5)
        for i in range(12):
            obj.center_x_mm = float(i)
            obj.history.push(obj)
        self.assertEqual(obj.history.undo_depth(), 5)
        obj.history.clear()
        self.assertEqual(obj.history.undo_depth(), 0)
        self.assertEqual(obj.history.redo_depth(), 0)
        self.assertFalse(obj.history.can_undo())


class TestPatternRegistry(unittest.TestCase):
    def test_list_and_execute_all_patterns(self) -> None:
        patterns = DEFAULT_PATTERN_REGISTRY.list_patterns()
        self.assertGreaterEqual(len(patterns), 5)
        square   = box(0.0, 0.0, 20.0, 20.0)
        settings = PlotterSettings()
        for pat in patterns:
            strokes = pat.generate(square, spacing_mm=2.0, angle_deg=45.0, settings=settings)
            self.assertGreater(len(strokes), 0, f"Pattern {pat.pattern_id} returned 0 strokes")


class TestDialectRegistry(unittest.TestCase):
    def _sample_job(self) -> PlotJob:
        l1 = ColourLayer(name="Layer A", hex_color="#111111", outlines=[Polyline(points=[(10.0, 10.0), (30.0, 10.0)])])
        l2 = ColourLayer(name="Layer B", hex_color="#2563EB", outlines=[Polyline(points=[(10.0, 20.0), (30.0, 20.0)])])
        return PlotJob(source_path="sample.svg", layers=[l1, l2])

    def test_marlin_z_and_toggles(self) -> None:
        s = PlotterSettings(
            gcode_dialect=DIALECT_MARLIN_Z,
            gcode_auto_home=True,
            gcode_disable_steppers=True,
            gcode_pen_change_pause=True,
            gcode_dwell_enabled=True,
            gcode_dwell_s=0.2,
            enable_skirt=False,
        )
        lines = generate_gcode(self._sample_job(), s, include_skirt=True)
        joined = "\n".join(lines)
        self.assertIn("G28", joined)
        self.assertIn("M84", joined)
        self.assertIn("M400", joined)
        self.assertIn(";@PEN_SWAP", joined)
        self.assertNotIn("M0 ", joined)
        self.assertNotIn("M600", joined)
        self.assertIn("G4 P200", joined)
        self.assertNotIn("Skirt boundary", joined)

    def test_grbl_servo_profile(self) -> None:
        s = PlotterSettings(
            gcode_dialect=DIALECT_GRBL,
            gcode_auto_home=False,
            gcode_disable_steppers=False,
            gcode_pen_change_pause=False,
            gcode_dwell_enabled=True,
            gcode_dwell_s=0.15,
            servo_pen_down_pwm=220,
            servo_pen_up_pwm=0,
            enable_skirt=False,
        )
        lines = generate_gcode(self._sample_job(), s, include_skirt=False)
        joined = "\n".join(lines)
        self.assertIn("M3 S220", joined)
        self.assertIn("M5", joined)
        self.assertIn("G4 P0.15", joined)
        self.assertNotIn("$H", joined)
        self.assertNotIn("G1 Z", joined)

    def test_custom_template_and_config_roundtrip(self) -> None:
        s = PlotterSettings(gcode_dialect=DIALECT_CUSTOM, enable_skirt=False)
        lines = generate_gcode(self._sample_job(), s, include_skirt=False)
        self.assertGreater(len(lines), 5)
        self.assertEqual(s.machine_profile.gcode_dialect, DIALECT_CUSTOM)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "user_config.json"
            save_config_section(s, "pen_speeds", cfg)
            s2 = PlotterSettings()
            load_user_config(s2, cfg)
            self.assertEqual(s2.gcode_dialect, DIALECT_CUSTOM)


if __name__ == "__main__":
    unittest.main()
