# @author Alexey Ivanov
"""True pixel luminance measurement, density mapping, and Force Solid Blacks extraction."""

from typing import List, Optional, Tuple

import cv2
import numpy as np

from src.core.settings import (
    SHADING_CROSS,
    SHADING_SERPENTINE,
    ColourLayer,
    FilledRegion,
    PlotterSettings,
    Point2D,
)


def measure_mask_luminance(raw_gray: np.ndarray, mask: np.ndarray) -> float:
    """Return true mean luminance in [0.0, 1.0] from original grayscale pixels inside mask."""
    sel = raw_gray[mask > 0]
    if sel.size == 0:
        return 0.5
    return max(0.0, min(1.0, float(sel.mean()) / 255.0))


def apply_luminance_density(layer: ColourLayer) -> None:
    """Map layer mean_luminance to airy, readable pen-plotter spacing and disable white fills."""
    lum = layer.effective_luminance()
    if lum >= 0.82:
        layer.shading_enabled = False
        return

    layer.shading_enabled = True
    if lum < 0.22:
        layer.shading_mode = SHADING_CROSS
        layer.spacing_mm   = 1.15
        return
    if lum < 0.45:
        layer.shading_mode = SHADING_SERPENTINE
        layer.spacing_mm   = 1.45
        return
    if lum < 0.70:
        layer.shading_mode = SHADING_SERPENTINE
        layer.spacing_mm   = 2.20
        return
    layer.shading_mode = SHADING_SERPENTINE
    layer.spacing_mm   = 3.20


def _smooth_contour_pts(cnt: np.ndarray, eps: float) -> List[Point2D]:
    from src.vision.cel_color import _chaikin_smooth_closed
    approx = cv2.approxPolyDP(cnt, eps, True)
    pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return _chaikin_smooth_closed(pts, iterations=1) if len(pts) >= 4 else pts


def _extract_black_holes(
    contours, hier, parent_idx: int, min_hole_area: float, eps: float
) -> Tuple[List[List[Point2D]], List[np.ndarray]]:
    holes:     List[List[Point2D]] = []
    hole_cnts: List[np.ndarray]    = []
    child = hier[parent_idx][2]
    while child != -1:
        nxt = hier[child][0]
        if cv2.contourArea(contours[child]) >= min_hole_area:
            hp = _smooth_contour_pts(contours[child], eps)
            if len(hp) >= 4:
                holes.append(hp)
                hole_cnts.append(contours[child])
        child = nxt
    return holes, hole_cnts


def extract_deep_blacks_layer_and_mask(
    rgb: np.ndarray, settings: PlotterSettings, start_rid: int = 1
) -> Tuple[Optional[ColourLayer], Optional[np.ndarray]]:
    """Extract pitch-black pixels (< black_fill_cutoff) into a cross-hatch layer + mask."""
    from src.vision.cel_color import _region_pole

    raw_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    smooth   = cv2.bilateralFilter(raw_gray, d=5, sigmaColor=25, sigmaSpace=25)
    cutoff   = max(10, min(140, int(settings.black_fill_cutoff)))
    mask     = (smooth < cutoff).astype(np.uint8) * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask   = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask   = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    if int(mask.sum()) == 0:
        return None, None

    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None:
        return None, None

    hier     = hierarchy[0]
    min_area = max(25.0, float(settings.raster_min_area_px) * 0.4)
    min_hole = 8.0
    eps      = max(0.8, float(settings.raster_simplify_eps))
    regions: List[FilledRegion] = []
    rid      = start_rid

    for idx in range(len(contours)):
        if hier[idx][3] != -1: continue
        if cv2.contourArea(contours[idx]) < min_area: continue
        ext_pts = _smooth_contour_pts(contours[idx], eps)
        if len(ext_pts) < 4: continue
        holes, hole_cnts = _extract_black_holes(contours, hier, idx, min_hole, eps)
        center, radius   = _region_pole(mask.shape, contours[idx], hole_cnts)
        regions.append(FilledRegion(exterior=ext_pts, holes=holes, region_id=rid, center=center, radius=radius))
        rid += 1

    if not regions:
        return None, None

    layer = ColourLayer(
        name="Deep Blacks (Filled)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=True,
        shading_mode=SHADING_CROSS,
        spacing_mm=1.15,
        angle_deg=45.0,
        draw_outlines=False,
        mean_luminance=measure_mask_luminance(raw_gray, mask),
        regions=regions,
    )
    return layer, mask


def extract_deep_blacks_layer(
    rgb: np.ndarray, settings: PlotterSettings, start_rid: int = 1
) -> Optional[ColourLayer]:
    """Convenience wrapper returning only the Deep Blacks ColourLayer."""
    layer, _ = extract_deep_blacks_layer_and_mask(rgb, settings, start_rid=start_rid)
    return layer
