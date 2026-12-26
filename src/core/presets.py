# @author Alexey Ivanov
"""Built-in and user-saved Vectorizer + Shading presets for PlotterSlicer."""

from typing import Any, Dict, Tuple

from src.core.settings import SHADING_SERPENTINE, PlotterSettings

BUILTIN_PRESET_NAMES = ("Photo Portrait", "Colour Anime", "Black & White Manga")

PRESET_SETTINGS_KEYS = (
    "remove_background",
    "pass_neural_ink",
    "pass_opencv_ink",
    "pass_brightness_shadows",
    "pass_color_regions",
    "pass_cbn_labels",
    "pass_photo_engraving",
    "photo_detail_lines",
    "auto_luminance_density",
    "force_solid_blacks",
    "raster_ignore_white",
    "auto_bw_mode",
    "plot_region_numbers",
    "bg_subject_cutoff",
    "photo_levels",
    "black_fill_cutoff",
    "bright_line_suppression",
    "line_art_sensitivity",
    "line_art_texture_cleanup",
    "potrace_turdsize",
    "potrace_alphamax",
    "raster_max_colors",
    "colour_chroma_weight",
    "raster_white_threshold",
    "raster_smoothing",
    "raster_min_area_px",
    "raster_simplify_eps",
    "shading_density_scale",
    "tonal_gamma",
    "dark_fill_spacing_mm",
)


def get_builtin_presets() -> Dict[str, Dict[str, Any]]:
    """Return fresh copies of the built-in starter vectorizer + shading presets."""
    return {
        "Photo Portrait": {
            "remove_background":        False,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          True,
            "pass_brightness_shadows":  False,
            "pass_color_regions":       True,
            "pass_cbn_labels":          False,
            "pass_photo_engraving":     True,
            "photo_detail_lines":       True,
            "auto_luminance_density":   True,
            "force_solid_blacks":       True,
            "raster_ignore_white":      True,
            "auto_bw_mode":             True,
            "plot_region_numbers":      False,
            "bg_subject_cutoff":        0.45,
            "photo_levels":             4,
            "black_fill_cutoff":        55,
            "bright_line_suppression":  0.75,
            "line_art_sensitivity":     7,
            "line_art_texture_cleanup": 4,
            "potrace_turdsize":         25,
            "potrace_alphamax":         1.00,
            "raster_max_colors":        5,
            "colour_chroma_weight":     1.6,
            "raster_white_threshold":   235,
            "raster_smoothing":         5,
            "raster_min_area_px":       80.0,
            "raster_simplify_eps":      1.50,
            "shading_density_scale":    1.08,
            "tonal_gamma":              1.30,
            "dark_fill_spacing_mm":     1.50,
            "object_pattern":           SHADING_SERPENTINE,
            "object_angle_deg":         45.0,
        },
        "Colour Anime": {
            "remove_background":        False,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          False,
            "pass_brightness_shadows":  False,
            "pass_color_regions":       True,
            "pass_cbn_labels":          False,
            "pass_photo_engraving":     False,
            "photo_detail_lines":       False,
            "auto_luminance_density":   False,
            "force_solid_blacks":       False,
            "raster_ignore_white":      True,
            "auto_bw_mode":             False,
            "plot_region_numbers":      False,
            "bright_line_suppression":  0.0,
            "shading_density_scale":    1.00,
            "tonal_gamma":              1.15,
            "dark_fill_spacing_mm":     0.45,
            "object_pattern":           "",
            "object_angle_deg":         45.0,
        },
        "Black & White Manga": {
            "remove_background":        False,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          False,
            "pass_brightness_shadows":  False,
            "pass_color_regions":       True,
            "pass_cbn_labels":          False,
            "pass_photo_engraving":     False,
            "photo_detail_lines":       False,
            "auto_luminance_density":   True,
            "force_solid_blacks":       False,
            "raster_ignore_white":      True,
            "auto_bw_mode":             True,
            "plot_region_numbers":      False,
            "bright_line_suppression":  0.25,
            "shading_density_scale":    1.00,
            "tonal_gamma":              1.15,
            "dark_fill_spacing_mm":     0.45,
            "object_pattern":           "",
            "object_angle_deg":         45.0,
        },
    }


def extract_preset_dict(
    settings: PlotterSettings, object_pattern: str = "", object_angle_deg: float = 45.0
) -> Dict[str, Any]:
    """Capture current vectorizer and shading recipe from PlotterSettings."""
    out: Dict[str, Any] = {k: getattr(settings, k) for k in PRESET_SETTINGS_KEYS if hasattr(settings, k)}
    out["object_pattern"]   = str(object_pattern)
    out["object_angle_deg"] = float(object_angle_deg)
    return out


def apply_preset_dict(settings: PlotterSettings, preset: Dict[str, Any]) -> Tuple[str, float]:
    """Apply preset fields onto settings and return (object_pattern, object_angle_deg)."""
    for k in PRESET_SETTINGS_KEYS:
        if k in preset and hasattr(settings, k):
            setattr(settings, k, preset[k])
    pattern = str(preset.get("object_pattern", ""))
    angle   = float(preset.get("object_angle_deg", settings.hatch_angle_deg))
    return pattern, angle
