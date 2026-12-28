# @author Alexey Ivanov
"""Photo Engraving pass: cumulative multi-angle cross-hatch bands + optional XDoG detail contours."""

from pathlib import Path
import subprocess
import tempfile
from typing import List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from src.core.settings import (
    SHADING_SERPENTINE,
    ColourLayer,
    FilledRegion,
    PlotterSettings,
    Point2D,
    Polyline,
)
from src.slicer.svg_parser import parse_svg
from src.vision.cel_color import _chaikin_smooth_closed, _region_pole
from src.vision.potrace_vectorizer import (
    _rescale_polylines,
    find_potrace_binary,
    potrace_subprocess_kwargs,
)

# (label, spacing_mm, angle_deg) ordered light -> deepest black
_LEVEL_PRESETS: List[Tuple[str, float, float]] = [
    ("Light Shadows", 3.20, 45.0),
    ("Midtones",      2.20, 135.0),
    ("Dark Tones",    1.45, 0.0),
    ("Deep Blacks",   1.15, 90.0),
    ("Extra Deep",    0.95, 22.5),
    ("Ultra Black",   0.85, 112.5),
]


def _preprocess_photo_gray(rgb: np.ndarray) -> np.ndarray:
    """Convert to grayscale, enhance local contrast on subject only, and denoise grain."""
    raw_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    clahe    = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = clahe.apply(raw_gray)
    # Keep pure-white background untouched so CLAHE never greys out paper/cutout bg.
    bg_mask  = raw_gray >= 250
    enhanced[bg_mask] = 255
    return cv2.bilateralFilter(enhanced, d=7, sigmaColor=35, sigmaSpace=35)


def _contour_to_smooth_pts(cnt: np.ndarray, eps: float) -> List[Point2D]:
    approx = cv2.approxPolyDP(cnt, eps, True)
    pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return _chaikin_smooth_closed(pts, iterations=1) if len(pts) >= 4 else pts


def _extract_holes(
    contours, hier, parent_idx: int, min_hole_area: float, eps: float
) -> Tuple[List[List[Point2D]], List[np.ndarray]]:
    holes:     List[List[Point2D]] = []
    hole_cnts: List[np.ndarray]    = []
    child = hier[parent_idx][2]
    while child != -1:
        nxt = hier[child][0]
        if cv2.contourArea(contours[child]) >= min_hole_area:
            hp = _contour_to_smooth_pts(contours[child], eps)
            if len(hp) >= 4:
                holes.append(hp)
                hole_cnts.append(contours[child])
        child = nxt
    return holes, hole_cnts


def _band_mask_to_regions(
    mask: np.ndarray, min_area: float, eps: float, start_rid: int
) -> Tuple[List[FilledRegion], int]:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None: return [], start_rid

    hier = hierarchy[0]
    out: List[FilledRegion] = []
    rid  = start_rid
    # Keep small bright eye rings & catchlight holes intact inside dark fur.
    min_hole = 8.0

    for idx in range(len(contours)):
        if hier[idx][3] != -1: continue
        if cv2.contourArea(contours[idx]) < min_area: continue
        ext_pts = _contour_to_smooth_pts(contours[idx], eps)
        if len(ext_pts) < 4: continue
        holes, hole_cnts = _extract_holes(contours, hier, idx, min_hole, eps)
        center, radius   = _region_pole(mask.shape, contours[idx], hole_cnts)
        out.append(FilledRegion(exterior=ext_pts, holes=holes, region_id=rid, center=center, radius=radius))
        rid += 1
    return out, rid


def _extract_xdog_detail_layer(
    gray: np.ndarray, raw_gray: np.ndarray, settings: PlotterSettings
) -> Optional[ColourLayer]:
    """Run high-threshold XDoG -> Potrace for crisp landmarks, clamped off white fur (lum > 0.80)."""
    potrace_bin = find_potrace_binary()
    if not potrace_bin:
        return None

    h, w     = gray.shape[:2]
    scale    = 2.0 if max(h, w) < 1400 else 1.0
    size     = (int(w * scale), int(h * scale))
    work     = cv2.resize(gray, size, interpolation=cv2.INTER_CUBIC) if scale > 1.0 else gray
    raw_work = cv2.resize(raw_gray, size, interpolation=cv2.INTER_CUBIC) if scale > 1.0 else raw_gray
    gf       = work.astype(np.float32) / 255.0

    g1   = cv2.GaussianBlur(gf, (0, 0), 1.0 * scale)
    g2   = cv2.GaussianBlur(gf, (0, 0), 2.4 * scale)
    dog  = g1 - 0.97 * g2
    sens = max(1, min(15, int(settings.line_art_sensitivity)))
    thr  = max(0.015, 0.060 - sens * 0.0025)
    # Clamp off pure white fur/highlights (raw_work > 204 => lum > 0.80).
    mask = ((dog < -thr) & (raw_work < 204)).astype(np.uint8) * 255
    if settings.bright_line_suppression > 0.0:
        from src.vision.luminance import suppress_bright_lines
        mask = suppress_bright_lines(mask, raw_work, settings.bright_line_suppression)

    k2   = np.ones((2, 2), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k2)
    if int(mask.sum()) == 0:
        return None

    bw_img     = Image.fromarray(255 - mask, mode="L").convert("1")
    area_scale = (mask.shape[0] * mask.shape[1]) / (1280.0 * 1850.0)
    turdsize   = max(10, int(round(max(20, settings.potrace_turdsize) * max(0.5, area_scale))))

    with tempfile.TemporaryDirectory() as tmp:
        bmp_path = Path(tmp) / "xdog.bmp"
        svg_path = Path(tmp) / "xdog.svg"
        bw_img.save(bmp_path, format="BMP")
        cmd = [
            potrace_bin, "-s",
            "-t", str(turdsize),
            "-a", f"{max(0.0, min(1.34, float(settings.potrace_alphamax))):.2f}",
            "-O", f"{max(0.0, float(settings.potrace_opttolerance)):.2f}",
            "-o", str(svg_path), str(bmp_path),
        ]
        subprocess.run(cmd, **potrace_subprocess_kwargs())
        svg_layers = parse_svg(str(svg_path), curve_steps=settings.curve_steps)

    outlines: List[Polyline] = []
    inv_scale = 1.0 / scale
    for lyr in svg_layers:
        outlines.extend(_rescale_polylines(lyr.outlines, inv_scale))
    if not outlines:
        return None

    return ColourLayer(
        name="Photo Detail Lines (XDoG)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.08,
        outlines=outlines,
    )


def extract_photo_engraving_layers(
    rgb: np.ndarray,
    settings: PlotterSettings,
    exclude_mask: Optional[np.ndarray] = None,
) -> List[ColourLayer]:
    """Extract cumulative multi-angle cross-hatch bands + optional XDoG detail lines."""
    from src.vision.luminance import apply_luminance_density, measure_mask_luminance

    raw_gray    = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray        = _preprocess_photo_gray(rgb)
    n_levels    = max(2, min(6, int(settings.photo_levels)))
    white_cap   = min(216, max(120, int(settings.raster_white_threshold) - 20))
    dark_min    = 52
    cutoffs     = np.linspace(float(white_cap), float(dark_min), n_levels)
    not_exclude = cv2.bitwise_not(exclude_mask) if exclude_mask is not None else None

    kernel   = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    min_area = max(35.0, float(settings.raster_min_area_px) * 0.6)
    eps      = max(0.8, float(settings.raster_simplify_eps))

    layers: List[ColourLayer] = []
    next_rid = 1

    for idx in range(n_levels):
        thr  = float(cutoffs[idx])
        mask = (gray < thr).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        if not_exclude is not None:
            mask = cv2.bitwise_and(mask, not_exclude)

        regions, next_rid = _band_mask_to_regions(mask, min_area, eps, next_rid)
        if not regions:
            continue

        # Measure true pixel luminance on this band's own tonal slice.
        if idx + 1 < n_levels:
            slice_mask = ((gray < thr) & (gray >= float(cutoffs[idx + 1]))).astype(np.uint8) * 255
        else:
            slice_mask = mask
        if not_exclude is not None:
            slice_mask = cv2.bitwise_and(slice_mask, not_exclude)
        mean_lum = measure_mask_luminance(raw_gray, slice_mask if int(slice_mask.sum()) > 0 else mask)

        stack_scale = 1.0 + 0.22 * max(0, n_levels - 2)
        label, sp_mm, ang_deg = _LEVEL_PRESETS[idx]
        lyr = ColourLayer(
            name=f"Engrave L{idx + 1}: {label}",
            hex_color="#111111",
            enabled=True,
            shading_enabled=True,
            shading_mode=SHADING_SERPENTINE,
            spacing_mm=sp_mm,
            spacing_scale=stack_scale,
            angle_deg=ang_deg,
            draw_outlines=False,
            mean_luminance=mean_lum,
            regions=regions,
        )
        if settings.auto_luminance_density:
            apply_luminance_density(lyr, settings, keep_mode=(n_levels >= 3))
        layers.append(lyr)

    if settings.photo_detail_lines:
        detail = _extract_xdog_detail_layer(gray, raw_gray, settings)
        if detail is not None:
            layers.append(detail)

    return layers
