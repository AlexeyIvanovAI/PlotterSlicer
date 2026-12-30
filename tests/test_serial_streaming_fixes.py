import os
import sys
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core.gcode import generate_gcode
from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Polyline
from src.hardware.streamer import GCodeStreamer
from src.slicer.gcode_dialects import MARKER_PEN_SWAP


_APP = QApplication.instance() or QApplication([])


class _FakeSerial:
    def __init__(self) -> None:
        self.is_open = True
        self.sent: list[str] = []
        self.reset_in_called = 0
        self.reset_out_called = 0
        self.in_waiting = 0

    def reset_input_buffer(self) -> None:
        self.reset_in_called += 1

    def reset_output_buffer(self) -> None:
        self.reset_out_called += 1

    def write(self, data: bytes) -> int:
        self.sent.append(data.decode("ascii").strip())
        return len(data)

    def flush(self) -> None:
        return None

    def readline(self) -> bytes:
        return b"ok\n"

    def close(self) -> None:
        self.is_open = False


class TestSerialStreamingFixes(unittest.TestCase):
    def test_sd_card_disabled_and_never_triggered(self) -> None:
        gs = GCodeStreamer("/dev/ttyUSB0", 115200, ["G21", "G90"], 1.4, 4.0, mode="sd_print")
        self.assertEqual(gs.mode, "usb_stream")

    def test_auto_bw_zero_swaps_and_no_m0_m600(self) -> None:
        job = PlotJob(
            source_path="cat.png",
            layers=[
                ColourLayer(
                    name="Layer A",
                    hex_color="#111111",
                    outlines=[Polyline(points=[(10.0, 10.0), (20.0, 10.0)])],
                ),
                ColourLayer(
                    name="Layer B",
                    hex_color="#1F2937",
                    outlines=[Polyline(points=[(20.0, 20.0), (30.0, 20.0)])],
                ),
            ],
        )
        s = PlotterSettings(auto_bw_mode=True, gcode_pen_change_pause=True)
        lines = generate_gcode(job, s, include_skirt=False)
        joined = "\n".join(lines)
        self.assertNotIn(MARKER_PEN_SWAP, joined)
        self.assertNotIn("M0 ", joined)
        self.assertNotIn("M25", joined)
        self.assertNotIn("M600", joined)

    def test_same_colour_layers_emit_zero_swaps(self) -> None:
        job = PlotJob(
            source_path="same_color.svg",
            layers=[
                ColourLayer(
                    name="Group 1",
                    hex_color="#111111",
                    outlines=[Polyline(points=[(10.0, 10.0), (20.0, 10.0)])],
                ),
                ColourLayer(
                    name="Group 2",
                    hex_color="#111111",
                    outlines=[Polyline(points=[(30.0, 30.0), (40.0, 30.0)])],
                ),
            ],
        )
        s = PlotterSettings(auto_bw_mode=False, gcode_pen_change_pause=True)
        lines = generate_gcode(job, s, include_skirt=False)
        joined = "\n".join(lines)
        self.assertNotIn(MARKER_PEN_SWAP, joined)

    def test_multicolor_swap_pauses_and_resumes_with_pen_up_first(self) -> None:
        job = PlotJob(
            source_path="multi.svg",
            layers=[
                ColourLayer(
                    name="Red",
                    hex_color="#FF0000",
                    outlines=[Polyline(points=[(10.0, 10.0), (20.0, 10.0)])],
                ),
                ColourLayer(
                    name="Blue",
                    hex_color="#0000FF",
                    outlines=[Polyline(points=[(50.0, 50.0), (60.0, 50.0)])],
                ),
            ],
        )
        s = PlotterSettings(auto_bw_mode=False, z_draw_mm=1.4, z_travel_mm=5.0, feed_z=300)
        lines = generate_gcode(job, s, include_skirt=False)
        joined = "\n".join(lines)
        self.assertEqual(joined.count(MARKER_PEN_SWAP), 1)
        self.assertIn("M400", joined)
        self.assertNotIn("M0 ", joined)
        self.assertNotIn("M600", joined)

        gs = GCodeStreamer("/dev/ttyUSB0", 115200, lines, z_draw_mm=1.4, z_travel_mm=5.0, feed_z=300)
        fake = _FakeSerial()
        gs._ser = fake

        # Auto-resume when swap pause signal fires
        def _resume_on_swap(*_args) -> None:
            threading.Timer(0.02, gs.request_resume).start()

        gs.pen_swap_pause.connect(_resume_on_swap)
        gs._drain_pending_input()
        self.assertEqual(fake.reset_in_called, 1)
        self.assertEqual(fake.reset_out_called, 1)

        swap_idx = next(i for i, ln in enumerate(lines) if ln.startswith(MARKER_PEN_SWAP))
        ok = gs._process_line(lines[swap_idx])
        self.assertTrue(ok)
        # Immediately after swap resume, G1 Z5.00 (pen_up_z) must be sent before any XY move
        self.assertIn("G1 Z5.00 F300", fake.sent)
        next_lines = [ln for ln in lines[swap_idx + 1 :] if ln.strip() and not ln.startswith(";")]
        self.assertTrue(next_lines[0].startswith("G1 Z5.00"))

    def test_sidebar_auto_width_and_no_horizontal_scroll(self) -> None:
        from PySide6.QtCore import Qt
        from src.ui.settings_panel import SettingsPanel

        s = PlotterSettings()
        panel = SettingsPanel(s)
        for area in panel._tab_areas:
            self.assertEqual(area.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
            self.assertTrue(area.widgetResizable())
        self.assertEqual(panel.layer_list.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)

        w_global = panel.preferred_width_for_tab(0)
        w_objects = panel.preferred_width_for_tab(1)
        panel.tabs.setCurrentIndex(1)
        _APP.processEvents()
        self.assertEqual(panel.maximumWidth(), w_objects)
        self.assertGreaterEqual(w_objects, w_global)
        inner_obj = panel._tab_areas[1].widget()
        self.assertLessEqual(inner_obj.sizeHint().width(), panel.width())
        panel.close()

    def test_auto_bw_layered_order_and_comments(self) -> None:
        from src.core.plate import BedObject, build_plate_job

        s = PlotterSettings(auto_bw_mode=True, optimize_paths=True)
        raw_layers = [
            ColourLayer(
                name="Wave Scanlines (Black)",
                hex_color="#111111",
                outlines=[Polyline(points=[(10.0, 10.0), (20.0, 10.0)])],
            ),
            ColourLayer(
                name="Flow-Field Strokes (Black)",
                hex_color="#111111",
                outlines=[Polyline(points=[(30.0, 10.0), (40.0, 10.0)])],
            ),
            ColourLayer(
                name="Neural Ink (Black)",
                hex_color="#111111",
                outlines=[Polyline(points=[(50.0, 10.0), (60.0, 10.0)])],
            ),
            ColourLayer(
                name="Deep Blacks (Filled)",
                hex_color="#111111",
                outlines=[Polyline(points=[(70.0, 10.0), (80.0, 10.0)])],
            ),
        ]
        obj = BedObject(1, "layered_cat", "cat.png", True, auto_bw=True, raw_layers=raw_layers)
        job, _, _ = build_plate_job([obj], s, slice_mode=True)
        self.assertEqual(
            [lyr.name for lyr in job.layers],
            [
                "Wave Scanlines (Black)",
                "Flow-Field Strokes (Black)",
                "Neural Ink (Black)",
                "Deep Blacks (Filled)",
            ],
        )
        gcode = generate_gcode(job, s, include_skirt=False)
        joined = "\n".join(gcode)
        self.assertNotIn(MARKER_PEN_SWAP, joined)
        self.assertNotIn("M0 ", joined)
        layer_comments = [ln for ln in gcode if ln.startswith("; LAYER: ")]
        self.assertEqual(
            layer_comments,
            [
                "; LAYER: Wave Scanlines (Black) (#111111)",
                "; LAYER: Flow-Field Strokes (Black) (#111111)",
                "; LAYER: Neural Ink (Black) (#111111)",
                "; LAYER: Deep Blacks (Filled) (#111111)",
            ],
        )


if __name__ == "__main__":
    unittest.main()
