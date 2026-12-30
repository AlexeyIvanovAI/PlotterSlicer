import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core.config_store import load_tracing_presets
from src.core.plate import BedObject
from src.core.settings import ColourLayer, PlotterSettings, Polyline
from src.ui.import_worker import ImportWorker
from src.ui.main_window import MainWindow

_APP = QApplication.instance() or QApplication([])


class TestWorkflowUX(unittest.TestCase):
    def test_import_worker_progress_and_error_handling(self) -> None:
        s = PlotterSettings()
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.png"
            Image.new("RGB", (64, 48), (120, 180, 220)).save(img_path)

            pcts: list[int] = []
            results: list[tuple] = []
            w_img = ImportWorker(1, str(img_path), s)
            w_img.progress.connect(lambda p, _m: pcts.append(p))
            w_img.finished_import.connect(lambda obj, meta: results.append((obj, meta)))
            w_img.run()

            self.assertGreaterEqual(len(pcts), 3)
            self.assertEqual(pcts, sorted(pcts))
            self.assertEqual(pcts[0], 5)
            self.assertEqual(len(results), 1)
            obj, meta = results[0]
            self.assertTrue(obj.is_raster)
            self.assertTrue(obj.trace_dirty)
            self.assertTrue(meta["is_raster"])

            svg_path = Path(tmp) / "sample.svg"
            svg_path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
                '<path d="M 10 10 L 90 90" stroke="#111111" fill="none"/></svg>',
                encoding="utf-8",
            )
            svg_pcts: list[int] = []
            svg_results: list[tuple] = []
            w_svg = ImportWorker(2, str(svg_path), s)
            w_svg.progress.connect(lambda p, _m: svg_pcts.append(p))
            w_svg.finished_import.connect(lambda obj, meta: svg_results.append((obj, meta)))
            w_svg.run()
            self.assertEqual(svg_pcts, sorted(svg_pcts))
            self.assertFalse(svg_results[0][0].is_raster)
            self.assertFalse(svg_results[0][0].trace_dirty)

            errs: list[str] = []
            w_bad = ImportWorker(3, str(Path(tmp) / "missing.png"), s)
            w_bad.failed.connect(errs.append)
            w_bad.run()
            self.assertEqual(len(errs), 1)

    def test_trace_image_label_and_no_auto_trace_on_settings_or_preset(self) -> None:
        win = MainWindow()
        self.assertEqual(win.settings_panel.btn_retrace.text(), "Trace Image")
        obj = BedObject(1, "cat.png", "cat.png", True, trace_dirty=False)
        win.objects.append(obj)
        win.selected_obj_id = 1

        with patch.object(win, "_start_trace_worker") as mock_trace:
            win.settings_panel.chk_remove_bg.setChecked(not win.settings_panel.chk_remove_bg.isChecked())
            self.assertTrue(obj.trace_dirty)
            mock_trace.assert_not_called()

            obj.trace_dirty = False
            idx = win.settings_panel.preset_combo.findData("flow_field_hd")
            self.assertGreaterEqual(idx, 0)
            win.settings_panel.preset_combo.setCurrentIndex(idx)
            self.assertTrue(win.settings_panel.chk_pass_flow.isChecked())
            self.assertTrue(obj.trace_dirty)
            mock_trace.assert_not_called()

            obj.trace_dirty = False
            win.settings_panel.btn_apply_preset.click()
            self.assertTrue(obj.trace_dirty)
            mock_trace.assert_not_called()
        win.close()

    def test_slice_auto_trace_chain_and_independence_toggle(self) -> None:
        win = MainWindow()
        dirty_raster = BedObject(1, "r1.png", "r1.png", True, trace_dirty=True)
        clean_raster = BedObject(
            2, "r2.png", "r2.png", True, trace_dirty=False,
            raw_layers=[ColourLayer(name="Ink", hex_color="#111111", outlines=[Polyline(points=[(1.0, 1.0), (5.0, 5.0)])])],
        )
        svg_obj = BedObject(
            3, "v.svg", "v.svg", False, trace_dirty=False,
            raw_layers=[ColourLayer(name="SVG", hex_color="#111111", outlines=[Polyline(points=[(2.0, 2.0), (8.0, 8.0)])])],
        )
        win.objects.extend([dirty_raster, clean_raster, svg_obj])
        win.selected_obj_id = 1

        # Checked: chains dirty raster first, skipping clean raster and SVG
        with patch.object(win, "_start_trace_worker") as mock_trace:
            win.slice_current()
            self.assertTrue(win._pending_slice_after_trace)
            self.assertEqual(win._trace_queue, [])
            mock_trace.assert_called_once()
            self.assertEqual(mock_trace.call_args[0][0].object_id, 1)

        # Trace error clears pending slice chain
        with patch("src.ui.main_window.QMessageBox.critical"):
            win._on_trace_failed(1, "bad trace")
        self.assertFalse(win._pending_slice_after_trace)

        # Trace completion triggers slice_current once dirty raster is clean
        win._pending_slice_after_trace = True
        with patch.object(win, "slice_current") as mock_slice:
            win._on_trace_finished(
                1,
                [ColourLayer(name="Traced", hex_color="#111111", outlines=[Polyline(points=[(1.0, 1.0), (4.0, 4.0)])])],
                None,
            )
            self.assertFalse(dirty_raster.trace_dirty)
            self.assertFalse(win._pending_slice_after_trace)
            mock_slice.assert_called_once()

        # Unchecked: skips tracing even if dirty
        dirty_raster.trace_dirty = True
        win.chk_auto_trace_before_slice.setChecked(False)
        with patch.object(win, "_start_trace_worker") as mock_trace, patch("src.ui.main_window.SliceWorker") as mock_sw:
            mock_sw.return_value = MagicMock()
            win.slice_current()
            mock_trace.assert_not_called()
            mock_sw.assert_called_once()
        win.close()

    def test_exact_10_presets_and_user_config_intact(self) -> None:
        expected = [
            "default",
            "Photo Portrait (alpha)",
            "Colour Anime (alpha)",
            "flow_field_hd",
            "wave_scanlines_hd",
            "spiral_halftone_hd",
            "topo_contours_hd",
            "Black & White Manga(best)",
            "focusOnTarget+Background",
            "OnlyTarget",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            fresh = load_tracing_presets(Path(tmp) / "missing.json")
            self.assertEqual(list(fresh.keys()), expected)
            self.assertEqual(fresh["Black & White Manga(best)"]["photo_levels"], 2)
            self.assertEqual(fresh["focusOnTarget+Background"]["black_fill_cutoff"], 19)
            self.assertTrue(fresh["OnlyTarget"]["remove_background"])

        presets = load_tracing_presets()
        self.assertEqual(len(presets), 10)
        self.assertEqual(list(presets.keys()), expected)
        for removed in ("doublecats", "Black & White Manga", "Black & White Manga (Audited)", "JolleCatBest"):
            self.assertNotIn(removed, presets)

        win = MainWindow()
        self.assertEqual(win.settings_panel.preset_combo.currentData(), "default")
        win.close()

        uc = json.loads((ROOT / "user_config.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(uc["pen_speeds"]["z_draw_mm"], 2.16)
        self.assertAlmostEqual(uc["pen_speeds"]["z_travel_mm"], 2.4)


if __name__ == "__main__":
    unittest.main()
