# @author Alexey Ivanov
"""Unit tests for named tracing presets, user_config defaults, and white-BG SVG/PNG exports."""

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from src.core.config_store import (
    delete_tracing_preset,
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
from src.vision.svg_exporter import export_job_to_png, export_job_to_svg


class TestTracingPresets(unittest.TestCase):
    def test_builtin_photo_portrait_exact_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            presets = load_tracing_presets(Path(tmp) / "missing.json")
        self.assertIn("Photo Portrait", presets)
        self.assertIn("Colour Anime", presets)
        self.assertIn("Black & White Manga", presets)

        s = PlotterSettings()
        pat, ang = apply_preset_dict(s, presets["Photo Portrait"])
        self.assertFalse(s.remove_background)
        self.assertTrue(s.pass_neural_ink)
        self.assertTrue(s.pass_opencv_ink)
        self.assertFalse(s.pass_brightness_shadows)
        self.assertTrue(s.pass_color_regions)
        self.assertTrue(s.pass_photo_engraving)
        self.assertTrue(s.photo_detail_lines)
        self.assertTrue(s.auto_luminance_density)
        self.assertTrue(s.force_solid_blacks)
        self.assertTrue(s.auto_bw_mode)
        self.assertAlmostEqual(s.bright_line_suppression, 0.75)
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

            removed_builtin, _ = delete_tracing_preset("Photo Portrait", cfg)
            self.assertFalse(removed_builtin)

            removed_custom, after = delete_tracing_preset("My Pet Ink", cfg)
            self.assertTrue(removed_custom)
            self.assertNotIn("My Pet Ink", after)

    def test_repo_user_config_loads_tuned_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "user_config.json"
            self.assertFalse(load_user_config(PlotterSettings(), cfg))

            tuned = PlotterSettings(
                print_width_mm=150.3,
                print_height_mm=180.3,
                z_draw_mm=1.4,
                z_travel_mm=1.8,
                lock_image=True,
                lock_boundary=True,
            )
            save_config_section(tuned, "bed_scaling", cfg)
            save_config_section(tuned, "pen_speeds", cfg)

            s = PlotterSettings()
            self.assertTrue(load_user_config(s, cfg))
            self.assertAlmostEqual(s.print_width_mm, 150.3)
            self.assertAlmostEqual(s.print_height_mm, 180.3)
            self.assertAlmostEqual(s.z_draw_mm, 1.4)
            self.assertAlmostEqual(s.z_travel_mm, 1.8)
            self.assertTrue(s.lock_image)
            self.assertTrue(s.lock_boundary)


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


if __name__ == "__main__":
    unittest.main()
