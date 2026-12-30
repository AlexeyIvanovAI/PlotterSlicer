# @author Alexey Ivanov
"""Built-in and user-saved Vectorizer + Shading presets for PlotterSlicer."""

from typing import Any, Dict, List, Optional, Tuple

from src.core.settings import SHADING_SERPENTINE, ColourLayer, PlotterSettings

DEFAULT_PRESET_NAME = "default"

BUILTIN_PRESET_NAMES = (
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
)


def _single_art_preset(**overrides: Any) -> Dict[str, Any]:
    """Return a clean single-pass artistic preset with all other trace passes disabled."""
    base: Dict[str, Any] = {
        "remove_background":       True,
        "bg_subject_cutoff":       0.45,
        "pass_neural_ink":         False,
        "pass_opencv_ink":         False,
        "pass_brightness_shadows": False,
        "pass_color_regions":      False,
        "pass_cbn_labels":         False,
        "pass_photo_engraving":    False,
        "pass_flow_field_strokes": False,
        "pass_wave_scanlines":     False,
        "pass_spiral_halftone":    False,
        "pass_topo_contours":      False,
        "photo_detail_lines":      False,
        "force_solid_blacks":      False,
        "auto_bw_mode":            True,
        "raster_ignore_white":     True,
        "raster_white_threshold":  238,
        "art_shadow_lift":         0.18,
        "art_clahe_enabled":       True,
        "art_unsharp_amount":      0.45,
        "art_r_weight":            0.299,
        "art_g_weight":            0.587,
        "art_b_weight":            0.114,
        "hatch_angle_deg":         45.0,
        "object_pattern":          "",
        "object_angle_deg":        45.0,
    }
    base.update(overrides)
    return base

PRESET_SETTINGS_KEYS = (
    "remove_background",
    "pass_neural_ink",
    "pass_opencv_ink",
    "pass_brightness_shadows",
    "pass_color_regions",
    "pass_cbn_labels",
    "pass_photo_engraving",
    "pass_flow_field_strokes",
    "pass_wave_scanlines",
    "pass_spiral_halftone",
    "pass_topo_contours",
    "photo_detail_lines",
    "auto_luminance_density",
    "force_solid_blacks",
    "raster_ignore_white",
    "auto_bw_mode",
    "plot_region_numbers",
    "bg_subject_cutoff",
    "photo_levels",
    "black_fill_cutoff",
    "ink_protect_margin_px",
    "flow_stroke_length_px",
    "flow_smoothness",
    "flow_density_threshold",
    "wave_spacing_px",
    "wave_amplitude_px",
    "wave_edge_lock",
    "spiral_spacing_px",
    "spiral_amplitude_px",
    "topo_levels",
    "topo_smoothness",
    "art_shadow_lift",
    "art_clahe_enabled",
    "art_unsharp_amount",
    "art_r_weight",
    "art_g_weight",
    "art_b_weight",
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
    "hatch_angle_deg",
)


def get_builtin_presets() -> Dict[str, Dict[str, Any]]:
    """Return fresh copies of the built-in starter vectorizer + shading presets."""
    return {
        "default": {
            "auto_bw_mode":             True,
            "auto_luminance_density":   True,
            "bg_subject_cutoff":        0.25,
            "black_fill_cutoff":        55,
            "bright_line_suppression":  0.25,
            "colour_chroma_weight":     1.6,
            "dark_fill_spacing_mm":     1.5,
            "force_solid_blacks":       True,
            "line_art_sensitivity":     7,
            "line_art_texture_cleanup": 4,
            "object_angle_deg":         45.0,
            "object_pattern":           SHADING_SERPENTINE,
            "pass_brightness_shadows":  False,
            "pass_cbn_labels":          False,
            "pass_color_regions":       True,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          True,
            "pass_photo_engraving":     True,
            "photo_detail_lines":       True,
            "photo_levels":             4,
            "plot_region_numbers":      False,
            "potrace_alphamax":         1.0,
            "potrace_turdsize":         25,
            "raster_ignore_white":      True,
            "raster_max_colors":        5,
            "raster_min_area_px":       80.0,
            "raster_simplify_eps":      1.5,
            "raster_smoothing":         5,
            "raster_white_threshold":   235,
            "remove_background":        False,
            "shading_density_scale":    1.18,
            "tonal_gamma":              1.3,
        },
        "Photo Portrait (alpha)": {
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
        "Colour Anime (alpha)": {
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
        "flow_field_hd": _single_art_preset(
            pass_flow_field_strokes=True,
            flow_stroke_length_px=24,
            flow_smoothness=2.8,
            flow_density_threshold=0.18,
            tonal_gamma=1.15,
        ),
        "wave_scanlines_hd": _single_art_preset(
            pass_wave_scanlines=True,
            wave_spacing_px=5,
            wave_amplitude_px=2.2,
            wave_edge_lock=0.65,
            hatch_angle_deg=0.0,
            object_angle_deg=0.0,
            tonal_gamma=1.20,
        ),
        "spiral_halftone_hd": _single_art_preset(
            pass_spiral_halftone=True,
            spiral_spacing_px=5.0,
            spiral_amplitude_px=2.2,
            tonal_gamma=1.25,
        ),
        "topo_contours_hd": _single_art_preset(
            pass_topo_contours=True,
            topo_levels=16,
            topo_smoothness=1.8,
            tonal_gamma=1.15,
        ),
        "Black & White Manga(best)": {
            "auto_bw_mode":             True,
            "auto_luminance_density":   True,
            "bg_subject_cutoff":        0.4,
            "black_fill_cutoff":        30,
            "bright_line_suppression":  0.35,
            "colour_chroma_weight":     0.8,
            "dark_fill_spacing_mm":     1.3,
            "flow_density_threshold":   0.25,
            "flow_smoothness":          4.0,
            "flow_stroke_length_px":    18,
            "force_solid_blacks":       False,
            "ink_protect_margin_px":    0,
            "layer_states": [
                {"angle_deg": 45.0, "draw_outlines": False, "enabled": True, "hex_color": "#111111", "name": "Engrave L1: Light Shadows", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": 135.0, "draw_outlines": False, "enabled": True, "hex_color": "#111111", "name": "Engrave L2: Midtones", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#E7E7E7", "name": "Light Grey (#E7E7E7)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#D2D2D2", "name": "Light Grey (#D2D2D2)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#BFBFBF", "name": "Cool Grey (#BFBFBF)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#AAAAAA", "name": "Cool Grey (#AAAAAA)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#969696", "name": "Cool Grey (#969696)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#848484", "name": "Cool Grey (#848484)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#707070", "name": "Cool Grey (#707070)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#5E5E5E", "name": "Cool Grey (#5E5E5E)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#4C4C4C", "name": "Cool Grey (#4C4C4C)", "shading_enabled": True, "shading_mode": "serpentine_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#3D3D3D", "name": "Cool Grey (#3D3D3D)", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#2F2F2F", "name": "Charcoal (#2F2F2F)", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": False, "enabled": True, "hex_color": "#1E1E1E", "name": "Charcoal (#1E1E1E)", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Neural Ink (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#1F2937", "name": "OpenCV Ink (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Flow-Field Strokes (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
            ],
            "line_art_sensitivity":     9,
            "line_art_texture_cleanup": 1,
            "object_angle_deg":         45.0,
            "object_pattern":           "",
            "pass_brightness_shadows":  False,
            "pass_cbn_labels":          False,
            "pass_color_regions":       True,
            "pass_flow_field_strokes":  True,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          True,
            "pass_photo_engraving":     True,
            "pass_spiral_halftone":     False,
            "pass_topo_contours":       False,
            "pass_wave_scanlines":      False,
            "photo_detail_lines":       False,
            "photo_levels":             2,
            "plot_region_numbers":      False,
            "potrace_alphamax":         1.0,
            "potrace_turdsize":         6,
            "raster_ignore_white":      False,
            "raster_max_colors":        12,
            "raster_min_area_px":       20.0,
            "raster_simplify_eps":      0.3,
            "raster_smoothing":         1,
            "raster_white_threshold":   215,
            "remove_background":        False,
            "shading_density_scale":    0.65,
            "spiral_amplitude_px":      2.8,
            "spiral_spacing_px":        6.0,
            "tonal_gamma":              1.15,
            "topo_levels":              8,
            "topo_smoothness":          3.0,
            "wave_amplitude_px":        3.5,
            "wave_edge_lock":           0.6,
            "wave_spacing_px":          8,
        },
        "focusOnTarget+Background": {
            "art_b_weight":             0.08,
            "art_clahe_enabled":        True,
            "art_g_weight":             0.92,
            "art_r_weight":             0.18,
            "art_shadow_lift":          0.45,
            "art_unsharp_amount":       0.65,
            "auto_bw_mode":             True,
            "auto_luminance_density":   True,
            "bg_subject_cutoff":        0.55,
            "black_fill_cutoff":        19,
            "bright_line_suppression":  0.45,
            "colour_chroma_weight":     1.6,
            "dark_fill_spacing_mm":     0.8,
            "flow_density_threshold":   0.22,
            "flow_smoothness":          2.8,
            "flow_stroke_length_px":    16,
            "force_solid_blacks":       True,
            "hatch_angle_deg":          45.0,
            "ink_protect_margin_px":    0,
            "layer_states": [
                {"angle_deg": 45.0, "draw_outlines": False, "enabled": True, "hex_color": "#111111", "name": "Deep Blacks (Filled)", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Neural Ink (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Flow-Field Strokes (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Wave Scanlines (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
            ],
            "line_art_sensitivity":     7,
            "line_art_texture_cleanup": 4,
            "object_angle_deg":         45.0,
            "object_pattern":           SHADING_SERPENTINE,
            "pass_brightness_shadows":  False,
            "pass_cbn_labels":          False,
            "pass_color_regions":       False,
            "pass_flow_field_strokes":  True,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          False,
            "pass_photo_engraving":     False,
            "pass_spiral_halftone":     False,
            "pass_topo_contours":       False,
            "pass_wave_scanlines":      True,
            "photo_detail_lines":       True,
            "photo_levels":             4,
            "plot_region_numbers":      False,
            "potrace_alphamax":         1.0,
            "potrace_turdsize":         60,
            "raster_ignore_white":      True,
            "raster_max_colors":        3,
            "raster_min_area_px":       80.0,
            "raster_simplify_eps":      1.5,
            "raster_smoothing":         5,
            "raster_white_threshold":   230,
            "remove_background":        False,
            "shading_density_scale":    1.05,
            "spiral_amplitude_px":      2.8,
            "spiral_spacing_px":        6.0,
            "tonal_gamma":              1.45,
            "topo_levels":              8,
            "topo_smoothness":          3.0,
            "wave_amplitude_px":        3.5,
            "wave_edge_lock":           0.6,
            "wave_spacing_px":          8,
        },
        "OnlyTarget": {
            "auto_bw_mode":             True,
            "auto_luminance_density":   True,
            "bg_subject_cutoff":        0.25,
            "black_fill_cutoff":        55,
            "bright_line_suppression":  0.25,
            "colour_chroma_weight":     1.6,
            "dark_fill_spacing_mm":     1.5,
            "flow_density_threshold":   0.25,
            "flow_smoothness":          4.0,
            "flow_stroke_length_px":    18,
            "force_solid_blacks":       True,
            "hatch_angle_deg":          45.0,
            "ink_protect_margin_px":    0,
            "layer_states": [
                {"angle_deg": 45.0, "draw_outlines": False, "enabled": True, "hex_color": "#111111", "name": "Deep Blacks (Filled)", "shading_enabled": True, "shading_mode": "cross_hatch", "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Neural Ink (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#1F2937", "name": "OpenCV Ink (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Flow-Field Strokes (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
                {"angle_deg": None, "draw_outlines": True, "enabled": True, "hex_color": "#111111", "name": "Wave Scanlines (Black)", "shading_enabled": False, "shading_mode": None, "spacing_mm": None},
            ],
            "line_art_sensitivity":     7,
            "line_art_texture_cleanup": 4,
            "object_angle_deg":         45.0,
            "object_pattern":           SHADING_SERPENTINE,
            "pass_brightness_shadows":  False,
            "pass_cbn_labels":          False,
            "pass_color_regions":       False,
            "pass_flow_field_strokes":  True,
            "pass_neural_ink":          True,
            "pass_opencv_ink":          True,
            "pass_photo_engraving":     False,
            "pass_spiral_halftone":     False,
            "pass_topo_contours":       False,
            "pass_wave_scanlines":      True,
            "photo_detail_lines":       True,
            "photo_levels":             4,
            "plot_region_numbers":      False,
            "potrace_alphamax":         1.0,
            "potrace_turdsize":         25,
            "raster_ignore_white":      True,
            "raster_max_colors":        5,
            "raster_min_area_px":       80.0,
            "raster_simplify_eps":      1.5,
            "raster_smoothing":         5,
            "raster_white_threshold":   235,
            "remove_background":        True,
            "shading_density_scale":    1.18,
            "spiral_amplitude_px":      2.8,
            "spiral_spacing_px":        6.0,
            "tonal_gamma":              1.3,
            "topo_levels":              8,
            "topo_smoothness":          3.0,
            "wave_amplitude_px":        3.5,
            "wave_edge_lock":           0.6,
            "wave_spacing_px":          8,
        },
    }


def extract_layer_states(layers: List[ColourLayer]) -> List[Dict[str, Any]]:
    """Serialize per-layer enabled/style overrides from an object's ColourLayers."""
    return [
        {
            "name":            lyr.name,
            "enabled":         bool(lyr.enabled),
            "hex_color":       str(lyr.hex_color),
            "shading_enabled": bool(lyr.shading_enabled),
            "shading_mode":    lyr.shading_mode,
            "spacing_mm":      lyr.spacing_mm,
            "angle_deg":       float(lyr.angle_deg) if lyr.angle_deg is not None else None,
            "draw_outlines":   bool(lyr.draw_outlines),
        }
        for lyr in layers
    ]


def _apply_single_layer_state(lyr: ColourLayer, state: Dict[str, Any]) -> None:
    if "enabled" in state:         lyr.enabled = bool(state["enabled"])
    if "hex_color" in state:       lyr.hex_color = str(state["hex_color"])
    if "shading_enabled" in state: lyr.shading_enabled = bool(state["shading_enabled"])
    if "shading_mode" in state:    lyr.shading_mode = state["shading_mode"]
    if "spacing_mm" in state:      lyr.spacing_mm = state["spacing_mm"]
    if "angle_deg" in state:
        lyr.angle_deg = float(state["angle_deg"]) if state["angle_deg"] is not None else None
    if "draw_outlines" in state:   lyr.draw_outlines = bool(state["draw_outlines"])


def apply_layer_states(layers: List[ColourLayer], layer_states: List[Dict[str, Any]]) -> None:
    """Restore saved per-layer overrides onto matching layers by name or index."""
    if not layers or not layer_states:
        return

    used_indices = set()
    by_name: Dict[str, List[int]] = {}
    for idx, lyr in enumerate(layers):
        by_name.setdefault(lyr.name, []).append(idx)

    for idx, state in enumerate(layer_states):
        if not isinstance(state, dict):
            continue
        name    = str(state.get("name", ""))
        matches = [i for i in by_name.get(name, []) if i not in used_indices]
        target  = matches[0] if matches else (idx if idx < len(layers) and idx not in used_indices else -1)
        if target >= 0:
            used_indices.add(target)
            _apply_single_layer_state(layers[target], state)


def extract_preset_dict(
    settings: PlotterSettings,
    object_pattern: str = "",
    object_angle_deg: float = 45.0,
    layer_states: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Capture current vectorizer, shading, and optional per-layer recipe from PlotterSettings."""
    out: Dict[str, Any] = {k: getattr(settings, k) for k in PRESET_SETTINGS_KEYS if hasattr(settings, k)}
    out["object_pattern"]   = str(object_pattern)
    out["object_angle_deg"] = float(object_angle_deg)
    if layer_states:
        out["layer_states"] = list(layer_states)
    return out


def apply_preset_dict(settings: PlotterSettings, preset: Dict[str, Any]) -> Tuple[str, float]:
    """Apply preset fields onto settings, resetting omitted keys to defaults."""
    defaults = PlotterSettings()
    for k in PRESET_SETTINGS_KEYS:
        if hasattr(settings, k):
            val = preset[k] if k in preset else getattr(defaults, k)
            setattr(settings, k, val)
    pattern = str(preset.get("object_pattern", ""))
    angle   = float(preset.get("object_angle_deg", defaults.hatch_angle_deg))
    return pattern, angle
