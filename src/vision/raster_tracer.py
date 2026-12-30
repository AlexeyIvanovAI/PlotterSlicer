# @author Alexey Ivanov
"""Stackable multi-pass PNG/JPEG raster-to-vector tracer."""

from dataclasses import replace
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from src.core.settings import (
    PREPROCESS_BRIGHTNESS,
    PREPROCESS_INK,
    PREPROCESS_NEURAL,
    ColourLayer,
    PlotterSettings,
    Polyline,
)
from src.vision.cel_color import extract_cel_color_layers
from src.vision.line_art import extract_line_art
from src.vision.potrace_vectorizer import extract_potrace_line_art_and_mask, is_potrace_available
from src.vision.stick_font import render_number_strokes

MAX_TRACE_DIM = 1100


def _load_rgb_array(image_path: str) -> np.ndarray:
    """Load an image via Pillow, flatten alpha onto white, and resize if very large."""
    img = Image.open(image_path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg  = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img).convert("RGB")
    else:
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > MAX_TRACE_DIM:
        scale = MAX_TRACE_DIM / float(max(w, h))
        img   = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    return np.array(img, dtype=np.uint8)


def _emit(cb: Optional[Callable[[int, str], None]], pct: int, msg: str) -> None:
    if cb is not None:
        cb(pct, msg)


def _run_ink_pass(
    rgb: np.ndarray, settings: PlotterSettings, prep_mode: str, name: str, hex_color: str
) -> Tuple[Optional[ColourLayer], Optional[np.ndarray]]:
    pass_cfg = replace(settings, potrace_preprocess=prep_mode)
    if is_potrace_available():
        lyr, mask = extract_potrace_line_art_and_mask(rgb, pass_cfg)
        lyr.name      = name
        lyr.hex_color = hex_color
        return lyr, mask
    lyr           = extract_line_art(rgb, pass_cfg)
    lyr.name      = name
    lyr.hex_color = hex_color
    return lyr, None


def _merge_mask(cur: Optional[np.ndarray], nxt: Optional[np.ndarray]) -> Optional[np.ndarray]:
    if nxt is None: return cur
    if cur is None: return nxt
    return cv2.bitwise_or(cur, nxt)


def _region_pole(reg, mask_shape: Tuple[int, int]) -> Tuple[float, float, float]:
    reg_mask = np.zeros(mask_shape, dtype=np.uint8)
    ext_cnt  = np.array(reg.exterior, dtype=np.int32).reshape((-1, 1, 2))
    cv2.drawContours(reg_mask, [ext_cnt], -1, 255, thickness=-1)
    for h in reg.holes:
        if len(h) < 3: continue
        h_cnt = np.array(h, dtype=np.int32).reshape((-1, 1, 2))
        cv2.drawContours(reg_mask, [h_cnt], -1, 0, thickness=-1)
    dist   = cv2.distanceTransform(reg_mask, cv2.DIST_L2, 5)
    cy, cx = np.unravel_index(np.argmax(dist), dist.shape)
    return float(cx), float(cy), float(dist[cy, cx])


def _build_cbn_label_layer(color_layers: List[ColourLayer], mask_shape: Tuple[int, int]) -> ColourLayer:
    """Place single-stroke stick-font digits 1..X inside each colour region (Y-down image space)."""
    outlines: List[Polyline] = []
    for num_idx, lyr in enumerate(color_layers, start=1):
        for reg in lyr.regions:
            if len(reg.exterior) < 3: continue
            cx, cy, radius = _region_pole(reg, mask_shape)
            if radius < 9.0: continue
            digit_h = max(12.0, min(36.0, radius * 0.85))
            # Flip glyph Y around cy so digits read upright after transform_layers_to_bed flips Y.
            for stroke in render_number_strokes(num_idx, cx, cy, digit_h):
                flipped = [(px, 2.0 * cy - py) for px, py in stroke.points]
                outlines.append(Polyline(points=flipped, is_hatch=False, is_closed=False))

    return ColourLayer(
        name="CBN Labels (1-X)",
        hex_color="#2D5A9E",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        outlines=outlines,
    )


def _build_engrave_exclude_mask(
    black_mask: Optional[np.ndarray],
    ink_mask: Optional[np.ndarray],
    margin_px: int,
) -> Optional[np.ndarray]:
    """Combine Deep Blacks mask with a dilated ink halo when ink_protect_margin_px > 0."""
    out = black_mask
    if margin_px > 0 and ink_mask is not None and int(ink_mask.sum()) > 0:
        m = max(1, min(12, int(margin_px)))
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * m + 1, 2 * m + 1))
        halo = cv2.dilate(ink_mask, k)
        out = _merge_mask(out, halo)
    return out


def trace_raster_image(
    image_path: str,
    settings: PlotterSettings,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    rgb_override: Optional[np.ndarray] = None,
) -> List[ColourLayer]:
    """Execute all enabled stackable passes in order and return ColourLayers (ink/shadows last)."""
    _emit(progress_cb, 8, "Tracing: Loading image (8%)")
    rgb = np.ascontiguousarray(rgb_override.copy(), dtype=np.uint8) if rgb_override is not None else _load_rgb_array(image_path)

    active_steps = sum([
        bool(settings.remove_background),
        bool(settings.pass_neural_ink),
        bool(settings.pass_opencv_ink),
        bool(settings.pass_brightness_shadows),
        bool(settings.pass_flow_field_strokes),
        bool(settings.pass_wave_scanlines),
        bool(settings.pass_spiral_halftone),
        bool(settings.pass_topo_contours),
        bool(settings.pass_photo_engraving),
        bool(settings.force_solid_blacks),
        bool(settings.pass_color_regions or settings.pass_cbn_labels),
        bool(settings.pass_cbn_labels and settings.plot_region_numbers),
    ])
    step_span = 84.0 / float(max(1, active_steps))
    done      = 0

    fg_mask: Optional[np.ndarray] = None
    fg_luma: Optional[np.ndarray] = None
    rgb_tonal = rgb
    if settings.remove_background:
        from src.vision.bg_remover import remove_background_with_mask
        from src.vision.luminance import apply_foreground_luminance_to_rgb, normalize_foreground_luminance
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: Removing BG ({pct}%)")
        rgb, fg_mask = remove_background_with_mask(rgb, cutoff=settings.bg_subject_cutoff)
        fg_luma, fg_mask = normalize_foreground_luminance(rgb, fg_mask, settings.raster_white_threshold)
        rgb_tonal = apply_foreground_luminance_to_rgb(rgb, fg_luma, fg_mask)
        done += 1

    ink_layers:         List[ColourLayer] = []
    art_layers:         List[ColourLayer] = []
    solid_black_layers: List[ColourLayer] = []
    color_layers:       List[ColourLayer] = []
    label_layers:       List[ColourLayer] = []
    ink_mask: Optional[np.ndarray]        = None

    ink_passes = [
        (settings.pass_neural_ink, PREPROCESS_NEURAL, "Neural Ink (Black)", "#111111", rgb, False),
        (settings.pass_opencv_ink, PREPROCESS_INK, "OpenCV Ink (Black)", "#1F2937", rgb, False),
        (settings.pass_brightness_shadows, PREPROCESS_BRIGHTNESS, "Shadow Blocks (Black)", "#0F172A", rgb_tonal, True),
    ]
    for enabled, prep, name, hx, src_rgb, is_solid in ink_passes:
        if not enabled: continue
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: {name.split(' (')[0]} ({pct}%)")
        lyr, mask = _run_ink_pass(src_rgb, settings, prep, name, hx)
        if lyr is not None and lyr.outlines:
            (solid_black_layers if is_solid else ink_layers).append(lyr)
        ink_mask = _merge_mask(ink_mask, mask)
        done += 1

    art_passes = [
        (settings.pass_wave_scanlines,     "Wave Scanlines",     "src.vision.wave_scanlines",     "extract_wave_scanlines_layer"),
        (settings.pass_flow_field_strokes, "Flow-Field Strokes", "src.vision.flow_field_strokes", "extract_flow_field_strokes_layer"),
        (settings.pass_spiral_halftone,    "Spiral Halftone",    "src.vision.spiral_halftone",    "extract_spiral_halftone_layer"),
        (settings.pass_topo_contours,      "Topo Contours",      "src.vision.topo_contours",      "extract_topo_contours_layer"),
    ]
    art_luma: Optional[np.ndarray] = None
    if any(enabled for enabled, _, _, _ in art_passes):
        from src.vision.luminance import preprocess_art_luminance
        art_luma, _ = preprocess_art_luminance(rgb, settings, fg_mask=fg_mask)
    for enabled, label, mod_name, fn_name in art_passes:
        if not enabled: continue
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: {label} ({pct}%)")
        mod = __import__(mod_name, fromlist=[fn_name])
        lyr = getattr(mod, fn_name)(rgb_tonal, settings, luma_map=art_luma, fg_mask=fg_mask)
        if lyr.outlines:
            art_layers.append(lyr)
        done += 1

    black_mask: Optional[np.ndarray] = None
    black_lyr:  Optional[ColourLayer] = None
    if settings.force_solid_blacks:
        from src.vision.luminance import extract_deep_blacks_layer_and_mask
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: Deep Blacks ({pct}%)")
        black_lyr, black_mask = extract_deep_blacks_layer_and_mask(
            rgb_tonal,
            settings,
            r_weight=settings.art_r_weight,
            g_weight=settings.art_g_weight,
            b_weight=settings.art_b_weight,
        )
        done += 1

    if settings.pass_photo_engraving:
        from src.vision.photo_engraving import extract_photo_engraving_layers
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: Photo Engraving ({pct}%)")
        engrave_exclude = _build_engrave_exclude_mask(black_mask, ink_mask, settings.ink_protect_margin_px)
        color_layers.extend(extract_photo_engraving_layers(rgb_tonal, settings, exclude_mask=engrave_exclude))
        done += 1

    if settings.pass_color_regions or settings.pass_cbn_labels:
        pct = int(10 + done * step_span)
        _emit(progress_cb, pct, f"Tracing: Colour Regions ({pct}%)")
        keep_outlines = not bool(ink_layers or art_layers)
        extracted     = extract_cel_color_layers(
            rgb_tonal, settings, keep_outlines=keep_outlines, ink_mask=ink_mask, exclude_mask=black_mask
        )
        if settings.pass_color_regions:
            color_layers.extend(extracted)
        done += 1
        if settings.pass_cbn_labels and settings.plot_region_numbers and extracted:
            pct = int(10 + done * step_span)
            _emit(progress_cb, pct, f"Tracing: CBN Labels ({pct}%)")
            label_layers.append(_build_cbn_label_layer(extracted, rgb.shape[:2]))
            done += 1

    if black_lyr is not None:
        solid_black_layers.append(black_lyr)

    _emit(progress_cb, 100, "Done (100%)")
    return color_layers + label_layers + art_layers + ink_layers + solid_black_layers
