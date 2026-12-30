# @author Alexey Ivanov
"""Unit tests for named tracing presets, user_config defaults, and white-BG SVG/PNG exports."""

import os
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from PySide6.QtWidgets import QApplication

from src.core.config_store import (
    delete_tracing_preset,
    export_tracing_preset_file,
    import_tracing_preset_file,
    load_tracing_presets,
    load_user_config,
    save_config_section,
    save_tracing_preset,
)
from src.core.presets import apply_preset_dict, extract_preset_dict
from src.core.settings import (
    SHADING_SERPENTINE,
    ColourLayer,
    PlotJob,
    PlotterSettings,
    Polyline,
)
from src.ui.widgets import LabeledSliderSpinBox
from src.vision.svg_exporter import export_job_to_png, export_job_to_svg


def _qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    return app if app is not None else QApplication([])


class TestTracingPresets(unittest.TestCase):
    def test_builtin_photo_portrait_exact_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            presets = load_tracing_presets(Path(tmp) / "missing.json")
        self.assertIn("default", presets)
        self.assertIn("Photo Portrait (alpha)", presets)
        self.assertIn("Colour Anime (alpha)", presets)
        self.assertNotIn("Black & White Manga", presets)
        self.assertNotIn("doublecats", presets)

        s = PlotterSettings()
        pat, ang = apply_preset_dict(s, presets["Photo Portrait (alpha)"])
        self.assertFalse(s.remove_background)
        self.assertTrue(s.pass_neural_ink)
        self.assertTrue(s.pass_opencv_ink)
        self.assertFalse(s.pass_brightness_shadows)
        self.assertTrue(s.pass_color_regions)
        self.assertFalse(s.pass_cbn_labels)
        self.assertTrue(s.pass_photo_engraving)
        self.assertTrue(s.photo_detail_lines)
        self.assertTrue(s.auto_luminance_density)
        self.assertTrue(s.force_solid_blacks)
        self.assertTrue(s.raster_ignore_white)
        self.assertTrue(s.auto_bw_mode)
        self.assertFalse(s.plot_region_numbers)

        self.assertAlmostEqual(s.bg_subject_cutoff, 0.45)
        self.assertEqual(s.photo_levels, 4)
        self.assertAlmostEqual(s.bright_line_suppression, 0.75)
        self.assertEqual(s.potrace_turdsize, 25)
        self.assertAlmostEqual(s.potrace_alphamax, 1.00)
        self.assertAlmostEqual(s.colour_chroma_weight, 1.6)
        self.assertEqual(s.raster_white_threshold, 235)
        self.assertAlmostEqual(s.raster_min_area_px, 80.0)
        self.assertAlmostEqual(s.raster_simplify_eps, 1.50)

        self.assertAlmostEqual(s.shading_density_scale, 1.08)
        self.assertAlmostEqual(s.tonal_gamma, 1.30)
        self.assertAlmostEqual(s.dark_fill_spacing_mm, 1.50)
        self.assertEqual(pat, SHADING_SERPENTINE)
        self.assertAlmostEqual(ang, 45.0)

    def test_save_load_delete_custom_preset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "user_config.json"
            s   = PlotterSettings(shading_density_scale=1.75, tonal_gamma=1.40, dark_fill_spacing_mm=0.80)
            rec = extract_preset_dict(s, object_pattern="cross_hatch", object_angle_deg=30.0)
            save_tracing_preset("My Pet Ink", rec, cfg)

            loaded = load_tracing_presets(cfg)
            self.assertIn("My Pet Ink", loaded)
            s2 = PlotterSettings()
            pat, ang = apply_preset_dict(s2, loaded["My Pet Ink"])
            self.assertAlmostEqual(s2.shading_density_scale, 1.75)
            self.assertAlmostEqual(s2.tonal_gamma, 1.40)
            self.assertAlmostEqual(s2.dark_fill_spacing_mm, 0.80)
            self.assertEqual(pat, "cross_hatch")
            self.assertAlmostEqual(ang, 30.0)

            removed_builtin, _ = delete_tracing_preset("Photo Portrait (alpha)", cfg)
            self.assertFalse(removed_builtin)

            removed_custom, after = delete_tracing_preset("My Pet Ink", cfg)
            self.assertTrue(removed_custom)
            self.assertNotIn("My Pet Ink", after)

    def test_import_export_premade_preset_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg   = Path(tmp) / "user_config.json"
            share = Path(tmp) / "shared_preset.json"
            s     = PlotterSettings(shading_density_scale=1.42, tonal_gamma=1.18, dark_fill_spacing_mm=0.95)
            rec   = extract_preset_dict(s, object_pattern=SHADING_SERPENTINE, object_angle_deg=60.0)
            export_tracing_preset_file("Shared Ink", rec, share)

            name, presets = import_tracing_preset_file(share, cfg)
            self.assertEqual(name, "Shared Ink")
            self.assertIn("Shared Ink", presets)

            reloaded = load_tracing_presets(cfg)
            s2 = PlotterSettings()
            pat, ang = apply_preset_dict(s2, reloaded["Shared Ink"])
            self.assertAlmostEqual(s2.shading_density_scale, 1.42)
            self.assertAlmostEqual(s2.tonal_gamma, 1.18)
            self.assertAlmostEqual(s2.dark_fill_spacing_mm, 0.95)
            self.assertEqual(pat, SHADING_SERPENTINE)
            self.assertAlmostEqual(ang, 60.0)

    def test_repo_user_config_loads_tuned_defaults(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "user_config.json"
            cfg.write_text(
                json.dumps({
                    "bed_scaling": {
                        "print_width_mm": 150.3,
                        "print_height_mm": 180.3,
                        "lock_image": True,
                        "lock_boundary": True,
                    },
                    "pen_speeds": {
                        "z_draw_mm": 1.4,
                        "z_travel_mm": 1.8,
                    },
                }),
                encoding="utf-8",
            )
            s = PlotterSettings()
            self.assertTrue(load_user_config(s, cfg))
            self.assertAlmostEqual(s.print_width_mm, 150.3)
            self.assertAlmostEqual(s.print_height_mm, 180.3)
            self.assertAlmostEqual(s.z_draw_mm, 1.4)
            self.assertAlmostEqual(s.z_travel_mm, 1.8)
            self.assertTrue(s.lock_image)
            self.assertTrue(s.lock_boundary)
            # Absent keys retain PlotterSettings defaults cleanly
            self.assertAlmostEqual(s.bed_width_mm, 200.0)

    def test_default_preset_loads_and_slices(self) -> None:
        import numpy as np
        from src.core.plate import BedObject, build_plate_job, init_object_placement
        from src.core.presets import get_builtin_presets
        from src.vision.raster_tracer import trace_raster_image

        presets = get_builtin_presets()
        self.assertIn("default", presets)
        s = PlotterSettings()
        pat, ang = apply_preset_dict(s, presets["default"])
        self.assertFalse(s.remove_background)
        self.assertTrue(s.pass_photo_engraving)
        self.assertEqual(pat, SHADING_SERPENTINE)
        self.assertAlmostEqual(ang, 45.0)
        self.assertAlmostEqual(s.dark_fill_spacing_mm, 1.50)

        rgb = np.full((120, 160, 3), 240, dtype=np.uint8)
        rgb[20:100, 15:70] = (15, 15, 15)
        rgb[45:55, 30:40] = (140, 210, 90)
        rgb[25:100, 90:145] = (180, 130, 90)
        layers = trace_raster_image("", s, rgb_override=rgb)
        obj = BedObject(1, "default_test", "mem://cats", True, auto_bw=True, raw_layers=layers)
        init_object_placement(obj, s)
        job, _, _ = build_plate_job([obj], s, slice_mode=True)
        self.assertGreater(len(job.layers), 0)
        self.assertGreater(sum(len(l.all_polylines()) for l in job.layers if l.enabled), 0)


class TestSliderSpinBoxSync(unittest.TestCase):
    def test_float_and_int_bidirectional_sync(self) -> None:
        _qt_app()
        w_float = LabeledSliderSpinBox(0.30, 3.00, 1.08, decimals=2, step=0.05, suffix="x")
        w_float.slider.setValue(165)
        self.assertAlmostEqual(w_float.value(), 1.65)
        w_float.spin.setValue(2.25)
        self.assertEqual(w_float.slider.value(), 225)

        w_int = LabeledSliderSpinBox(15, 110, 55, decimals=0, step=1)
        w_int.slider.setValue(80)
        self.assertEqual(w_int.int_value(), 80)
        w_int.spin.setValue(42)
        self.assertEqual(w_int.slider.value(), 42)


class TestWhiteBgExports(unittest.TestCase):
    def _sample_job(self) -> PlotJob:
        lyr = ColourLayer(
            name="Ink",
            hex_color="#111111",
            outlines=[Polyline(points=[(30.0, 30.0), (170.0, 170.0), (170.0, 30.0), (30.0, 30.0)])],
        )
        return PlotJob(source_path="sample.png", layers=[lyr], bed_bounds=(30.0, 30.0, 170.0, 170.0))

    def test_svg_and_png_have_white_background(self) -> None:
        s   = PlotterSettings()
        job = self._sample_job()
        with tempfile.TemporaryDirectory() as tmp:
            svg_p = Path(tmp) / "out.svg"
            png_p = Path(tmp) / "out.png"
            export_job_to_svg(job, s, str(svg_p), include_white_bg=True)
            svg_txt = svg_p.read_text(encoding="utf-8")
            self.assertIn('fill="#ffffff"', svg_txt)
            self.assertIn('width="100%"', svg_txt)

            export_job_to_png(job, s, str(png_p), size_px=600, crop_to_artwork=True)
            img = Image.open(png_p)
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.getpixel((2, 2)), (255, 255, 255))
            # Confirm dark ink pixels were drawn (not an all-white blank image).
            extrema = img.convert("L").getextrema()
            self.assertLess(extrema[0], 50)


class TestVisionAuditFixes(unittest.TestCase):
    def test_opencv_ink_rejects_faint_stain_keeps_sharp_line(self) -> None:
        import numpy as np
        from src.core.settings import PREPROCESS_INK
        from src.vision.potrace_vectorizer import _build_opencv_ink

        rgb = np.full((120, 120, 3), 210, dtype=np.uint8)
        # Faint concrete stain (only 5 gray levels darker)
        rgb[15:40, 15:40] = 205
        # Sharp dark ink line (150 gray levels darker)
        rgb[75:79, 20:100] = 50

        s = PlotterSettings(
            potrace_preprocess=PREPROCESS_INK,
            line_art_sensitivity=9,
            line_art_texture_cleanup=1,
        )
        mask = _build_opencv_ink(rgb, s, scale=1.0)
        self.assertEqual(int(mask[15:40, 15:40].sum()), 0)
        self.assertGreater(int(mask[70:85, 20:100].sum()), 0)

    def test_engrave_exclude_mask_dilates_ink_halo(self) -> None:
        import numpy as np
        from src.vision.raster_tracer import _build_engrave_exclude_mask

        ink = np.zeros((40, 40), dtype=np.uint8)
        ink[20, 20] = 255
        self.assertIsNone(_build_engrave_exclude_mask(None, ink, margin_px=0))

        halo = _build_engrave_exclude_mask(None, ink, margin_px=2)
        self.assertIsNotNone(halo)
        self.assertEqual(int(halo[20, 22]), 255)
        self.assertEqual(int(halo[20, 25]), 0)

    def test_stacked_photo_engraving_scales_spacing_for_3_plus_levels(self) -> None:
        import numpy as np
        from src.vision.luminance import compute_physical_spacing
        from src.vision.photo_engraving import extract_photo_engraving_layers

        rgb = np.full((120, 120, 3), 180, dtype=np.uint8)
        rgb[10:110, 10:110] = 40  # dark foliage block
        s = PlotterSettings(
            photo_levels=4,
            photo_detail_lines=False,
            auto_luminance_density=True,
            raster_min_area_px=20.0,
        )
        layers = extract_photo_engraving_layers(rgb, s)
        self.assertGreaterEqual(len(layers), 3)
        for lyr in layers:
            self.assertEqual(lyr.shading_mode, SHADING_SERPENTINE)
            self.assertGreater(lyr.spacing_scale, 1.3)

        _, sp_single = compute_physical_spacing(0.20, s, SHADING_SERPENTINE, spacing_scale=1.0)
        _, sp_scaled = compute_physical_spacing(0.20, s, SHADING_SERPENTINE, spacing_scale=1.44)
        self.assertGreater(sp_scaled, sp_single)


class TestFlowFieldAndLayerStates(unittest.TestCase):
    def test_flow_field_gradient_and_flat_black_fallback(self) -> None:
        import numpy as np
        from src.vision.flow_field_strokes import extract_flow_field_strokes_layer

        s = PlotterSettings(
            pass_flow_field_strokes=True,
            flow_stroke_length_px=16,
            flow_smoothness=3.0,
            flow_density_threshold=0.25,
        )
        grad = np.tile(np.linspace(20, 240, 120, dtype=np.uint8), (120, 1))
        rgb_grad = np.stack([grad, grad, grad], axis=-1)
        lyr_grad = extract_flow_field_strokes_layer(rgb_grad, s)
        self.assertGreater(len(lyr_grad.outlines), 5)
        self.assertTrue(all(len(p.points) >= 2 for p in lyr_grad.outlines))

        # Completely flat solid-black image (zero gradient everywhere) must still fill.
        rgb_black = np.zeros((100, 100, 3), dtype=np.uint8)
        lyr_black = extract_flow_field_strokes_layer(rgb_black, s)
        self.assertGreater(len(lyr_black.outlines), 10)

    def test_colour_layers_controls_and_per_layer_states_roundtrip(self) -> None:
        from src.core.presets import apply_layer_states, extract_layer_states

        layers = [
            ColourLayer(name="Sky", hex_color="#4488CC", enabled=False, shading_enabled=True, shading_mode=SHADING_SERPENTINE, angle_deg=30.0),
            ColourLayer(name="Ink", hex_color="#111111", enabled=True, shading_enabled=False, draw_outlines=True),
        ]
        s = PlotterSettings(
            auto_bw_mode=True,
            plot_region_numbers=True,
            shading_density_scale=1.25,
            tonal_gamma=1.45,
            dark_fill_spacing_mm=0.90,
            pass_flow_field_strokes=True,
            flow_stroke_length_px=22,
            flow_smoothness=5.5,
            flow_density_threshold=0.30,
        )
        recipe = extract_preset_dict(
            s,
            object_pattern=SHADING_SERPENTINE,
            object_angle_deg=75.0,
            layer_states=extract_layer_states(layers),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg   = Path(tmp) / "user_config.json"
            share = Path(tmp) / "layer_preset.json"
            export_tracing_preset_file("Layer Test", recipe, share)
            name, presets = import_tracing_preset_file(share, cfg)

        s2 = PlotterSettings()
        pat, ang = apply_preset_dict(s2, presets[name])
        self.assertTrue(s2.auto_bw_mode)
        self.assertTrue(s2.plot_region_numbers)
        self.assertTrue(s2.pass_flow_field_strokes)
        self.assertEqual(s2.flow_stroke_length_px, 22)
        self.assertAlmostEqual(s2.flow_smoothness, 5.5)
        self.assertAlmostEqual(s2.flow_density_threshold, 0.30)
        self.assertEqual(pat, SHADING_SERPENTINE)
        self.assertAlmostEqual(ang, 75.0)

        target_layers = [
            ColourLayer(name="Sky", hex_color="#000000", enabled=True),
        ]
        apply_layer_states(target_layers, presets[name]["layer_states"])
        self.assertFalse(target_layers[0].enabled)
        self.assertEqual(target_layers[0].hex_color, "#4488CC")
        self.assertAlmostEqual(target_layers[0].angle_deg, 30.0)


class TestPresetResetAndNewArtPasses(unittest.TestCase):
    def test_switching_to_old_preset_resets_new_pass_flags(self) -> None:
        s = PlotterSettings(
            pass_flow_field_strokes=True,
            pass_wave_scanlines=True,
            pass_spiral_halftone=True,
            pass_topo_contours=True,
        )
        old_json_preset = {
            "pass_neural_ink": True,
            "pass_opencv_ink": True,
            "object_pattern":  SHADING_SERPENTINE,
            "object_angle_deg": 45.0,
        }
        apply_preset_dict(s, old_json_preset)
        self.assertFalse(s.pass_flow_field_strokes)
        self.assertFalse(s.pass_wave_scanlines)
        self.assertFalse(s.pass_spiral_halftone)
        self.assertFalse(s.pass_topo_contours)

    def test_wave_spiral_topo_passes_gradient_and_white(self) -> None:
        import numpy as np
        from src.vision.spiral_halftone import extract_spiral_halftone_layer
        from src.vision.topo_contours import extract_topo_contours_layer
        from src.vision.wave_scanlines import extract_wave_scanlines_layer

        grad = np.tile(np.linspace(20, 220, 120, dtype=np.uint8), (120, 1))
        rgb_grad  = np.stack([grad, grad, grad], axis=-1)
        rgb_white = np.full((120, 120, 3), 255, dtype=np.uint8)
        s = PlotterSettings()

        for fn in (extract_wave_scanlines_layer, extract_spiral_halftone_layer, extract_topo_contours_layer):
            lyr_g = fn(rgb_grad, s)
            self.assertGreater(len(lyr_g.outlines), 0)
            self.assertTrue(all(len(p.points) >= 2 for p in lyr_g.outlines))
            lyr_w = fn(rgb_white, s)
            self.assertEqual(len(lyr_w.outlines), 0)

    def test_vector_eraser_aabb_culling_10k_strokes(self) -> None:
        import time
        from src.vision.vector_ops import VectorEditorState

        outlines = [
            Polyline(points=[(float(i % 100) * 10.0, float(i // 100) * 10.0), (float(i % 100) * 10.0 + 4.0, float(i // 100) * 10.0 + 4.0)])
            for i in range(10000)
        ]
        state = VectorEditorState([ColourLayer(name="Big", hex_color="#111111", outlines=outlines)])
        # Warm up AABB cache on first pass, then time repeated eraser drag move.
        hit1 = state.erase_at((502.0, 502.0), radius=6.0, active_layer_idx=0, snapshot=False)
        self.assertTrue(hit1)
        t0   = time.perf_counter()
        hit2 = state.erase_at((252.0, 252.0), radius=6.0, active_layer_idx=0, snapshot=False)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.assertTrue(hit2)
        self.assertLess(dt_ms, 150.0)

    def test_hd_art_profiles_are_independent_and_vary_tone(self) -> None:
        import math
        import numpy as np
        from src.core.presets import apply_preset_dict, get_builtin_presets
        from src.vision.spiral_halftone import SpiralHalftoneGenerator

        presets = get_builtin_presets()
        expected = {
            "flow_field_hd":      "pass_flow_field_strokes",
            "wave_scanlines_hd":  "pass_wave_scanlines",
            "spiral_halftone_hd": "pass_spiral_halftone",
            "topo_contours_hd":   "pass_topo_contours",
        }
        all_passes = (
            "pass_neural_ink", "pass_opencv_ink", "pass_brightness_shadows",
            "pass_color_regions", "pass_cbn_labels", "pass_photo_engraving",
            "pass_flow_field_strokes", "pass_wave_scanlines",
            "pass_spiral_halftone", "pass_topo_contours",
        )
        for name, target_flag in expected.items():
            s = PlotterSettings()
            apply_preset_dict(s, presets[name])
            enabled = [f for f in all_passes if getattr(s, f)]
            self.assertEqual(enabled, [target_flag])

        # Verify Spiral Halftone produces larger radial ripple on dark vs bright regions.
        gen = SpiralHalftoneGenerator(spacing_px=6.5, amplitude_px=2.8, white_cutoff=238, tonal_gamma=1.35)
        rgb_dark  = np.full((120, 120, 3), 25, dtype=np.uint8)
        rgb_light = np.full((120, 120, 3), 215, dtype=np.uint8)
        pts_dark  = [pt for pl in gen.generate(rgb_dark) for pt in pl.points]
        pts_light = [pt for pl in gen.generate(rgb_light) for pt in pl.points]
        self.assertGreater(len(pts_dark), 20)
        self.assertGreater(len(pts_light), 20)
        # Measure radial jitter (consecutive radius differences) on dark vs bright.
        r_dark  = [math.hypot(x - 60.0, y - 60.0) for x, y in pts_dark]
        r_light = [math.hypot(x - 60.0, y - 60.0) for x, y in pts_light]
        jitter_dark  = sum(abs(r_dark[i + 1] - r_dark[i]) for i in range(len(r_dark) - 1)) / len(r_dark)
        jitter_light = sum(abs(r_light[i + 1] - r_light[i]) for i in range(len(r_light) - 1)) / len(r_light)
        self.assertGreater(jitter_dark, jitter_light * 2.0)

    def test_foreground_clahe_normalization_ignores_background(self) -> None:
        import numpy as np
        from src.vision.luminance import normalize_foreground_luminance

        # Bright white background surrounding a low-contrast dark/mid subject.
        rgb = np.full((100, 100, 3), 255, dtype=np.uint8)
        fg_mask = np.zeros((100, 100), dtype=np.uint8)
        fg_mask[20:80, 20:80] = 255
        rgb[20:50, 20:80] = (30, 30, 30)
        rgb[50:80, 20:80] = (90, 90, 90)

        norm, out_mask = normalize_foreground_luminance(rgb, fg_mask=fg_mask)
        self.assertTrue(np.all(norm[out_mask == 0] == 1.0))
        fg_span = float(norm[out_mask > 0].max() - norm[out_mask > 0].min())
        self.assertGreater(fg_span, 0.70)

    def test_preprocess_art_luminance_controls(self) -> None:
        import numpy as np
        from src.vision.luminance import preprocess_art_luminance

        rgb = np.full((80, 80, 3), 255, dtype=np.uint8)
        rgb[10:70, 10:40] = (15, 15, 15)     # Neutral black subject
        rgb[10:70, 40:70] = (20, 100, 20)    # Dark green foliage
        rgb[35:38, 22:25] = (245, 245, 245)  # Tiny bright eye catchlight

        s_def = PlotterSettings(art_clahe_enabled=False, art_shadow_lift=0.0, art_unsharp_amount=0.0)
        luma_def, _ = preprocess_art_luminance(rgb, s_def)

        s_g = PlotterSettings(
            art_clahe_enabled=False, art_shadow_lift=0.20, art_unsharp_amount=0.45,
            art_r_weight=0.20, art_g_weight=1.10, art_b_weight=0.10,
        )
        luma_g, _ = preprocess_art_luminance(rgb, s_g)

        # Green foliage lifts significantly more than neutral black, and eye catchlight stays 1.0.
        self.assertGreater(float(luma_g[40, 55]), float(luma_def[40, 55]) + 0.12)
        self.assertGreater(float(luma_g[40, 55]), float(luma_g[40, 25]) + 0.25)
        self.assertEqual(float(luma_g[36, 23]), 1.0)

    def test_wave_scanlines_dynamic_range_and_phase(self) -> None:
        import numpy as np
        from src.vision.wave_scanlines import WaveScanlineGenerator

        gen = WaveScanlineGenerator(spacing_px=8, amplitude_px=4.6, edge_lock=0.65, angle_deg=0.0, white_cutoff=238)
        rgb_bright = np.full((80, 100, 3), 232, dtype=np.uint8)
        rgb_dark   = np.full((80, 100, 3), 20, dtype=np.uint8)

        pl_bright = gen.generate(rgb_bright)
        pl_dark   = gen.generate(rgb_dark)
        self.assertGreater(len(pl_bright), 0)
        self.assertGreater(len(pl_dark), 0)

        amp_bright = max(max(y for _, y in pl.points) - min(y for _, y in pl.points) for pl in pl_bright)
        amp_dark   = max(max(y for _, y in pl.points) - min(y for _, y in pl.points) for pl in pl_dark)
        self.assertLess(amp_bright, 0.1)
        self.assertGreater(amp_dark, 5.0)

    def test_flow_field_etf_dropout_and_cross_hatch(self) -> None:
        import numpy as np
        from src.vision.flow_field_strokes import FlowFieldStrokeGenerator

        gen = FlowFieldStrokeGenerator(stroke_length_px=24, smoothness=3.5, density_threshold=0.18, white_cutoff=238)
        rgb = np.full((120, 120, 3), 250, dtype=np.uint8)
        rgb[20:100, 10:55] = (15, 15, 15)    # Deep shadow block
        rgb[20:100, 65:110] = (140, 140, 140)  # Midtone block

        strokes = gen.generate(rgb)
        self.assertGreater(len(strokes), 10)
        # No stroke points in pure white top margin (y < 15).
        self.assertFalse(any(y < 15.0 for s in strokes for _, y in s.points))
        # Deep shadow block (x < 55) should have denser streamlines than midtone (x > 65).
        shadow_pts = sum(1 for s in strokes for x, _ in s.points if x < 55.0)
        mid_pts    = sum(1 for s in strokes for x, _ in s.points if x > 65.0)
        self.assertGreater(shadow_pts, mid_pts)


if __name__ == "__main__":
    unittest.main()
