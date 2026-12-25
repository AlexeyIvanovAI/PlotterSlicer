# @author Alexey Ivanov
"""Stage B: Gradient-matched tonal & CIELAB colour shading region extraction."""

from typing import List, Optional, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, FilledRegion, PlotterSettings, Point2D, Polyline


def _chaikin_smooth_closed(pts: List[Point2D], iterations: int = 2) -> List[Point2D]:
    if len(pts) < 4: return pts
    ring = pts[:-1] if pts[0] == pts[-1] else list(pts)
    for _ in range(iterations):
        nxt: List[Point2D] = []
        n = len(ring)
        for i in range(n):
            p0 = ring[i]
            p1 = ring[(i + 1) % n]
            nxt.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
            nxt.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
        ring = nxt
    ring.append(ring[0])
    return ring


def _contour_to_points(cnt: np.ndarray, epsilon: float) -> List[Point2D]:
    approx = cv2.approxPolyDP(cnt, epsilon, True)
    pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return _chaikin_smooth_closed(pts, iterations=2) if len(pts) >= 4 else pts


def _rgb_luminance(rgb: Tuple[int, int, int]) -> float:
    r, g, b = rgb
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _tone_spacing_scale(lum_01: float) -> float:
    """Map tonal brightness to shading density (darker -> tighter, lighter -> wider)."""
    if lum_01 < 0.30: return 0.65
    if lum_01 < 0.58: return 1.00
    return 1.55


def _extract_holes(
    contours, hier, parent_idx: int, min_area: float, eps: float, outlines: List[Polyline], keep_outlines: bool
) -> List[List[Point2D]]:
    holes: List[List[Point2D]] = []
    child = hier[parent_idx][2]
    while child != -1:
        nxt_child = hier[child][0]
        area      = cv2.contourArea(contours[child])
        hole_pts  = _contour_to_points(contours[child], eps) if area >= min_area * 0.5 else []
        child     = nxt_child
        if len(hole_pts) < 4: continue
        holes.append(hole_pts)
        if keep_outlines: outlines.append(Polyline(points=hole_pts, is_closed=True))
    return holes


def _mask_to_layer(
    mask: np.ndarray, rgb: Tuple[int, int, int], settings: PlotterSettings, keep_outlines: bool
) -> ColourLayer | None:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None: return None

    hier     = hierarchy[0]
    min_area = float(settings.raster_min_area_px)
    eps      = settings.raster_simplify_eps
    outlines: List[Polyline]     = []
    regions:  List[FilledRegion] = []

    for idx in range(len(contours)):
        if hier[idx][3] != -1: continue
        if cv2.contourArea(contours[idx]) < min_area: continue

        ext_pts = _contour_to_points(contours[idx], eps)
        if len(ext_pts) < 4: continue

        if keep_outlines:
            outlines.append(Polyline(points=ext_pts, is_closed=True))
        holes = _extract_holes(contours, hier, idx, min_area, eps, outlines, keep_outlines)
        regions.append(FilledRegion(exterior=ext_pts, holes=holes))

    if not regions: return None
    r, g, b   = rgb
    hex_color = f"#{r:02X}{g:02X}{b:02X}"
    lum_01    = _rgb_luminance(rgb)
    from src.vision.colour_by_number import describe_hex_color
    label = describe_hex_color(hex_color)
    return ColourLayer(
        name=f"{label} ({hex_color})",
        hex_color=hex_color,
        enabled=True,
        shading_enabled=True,
        spacing_scale=_tone_spacing_scale(lum_01),
        draw_outlines=keep_outlines,
        outlines=outlines,
        regions=regions,
    )


def extract_cel_color_layers(
    rgb: np.ndarray,
    settings: PlotterSettings,
    keep_outlines: bool = False,
    ink_mask: Optional[np.ndarray] = None,
) -> List[ColourLayer]:
    """Smooth gradients, chroma-weight CIELAB k-means, wall with ink_mask, and map tone to shading."""
    bgr    = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    smooth = max(1, min(10, int(settings.raster_smoothing)))
    sp, sr = 8 + smooth * 2, 16 + smooth * 4

    smoothed_bgr = cv2.pyrMeanShiftFiltering(bgr, sp=sp, sr=sr, maxLevel=1)
    lab          = cv2.cvtColor(smoothed_bgr, cv2.COLOR_BGR2LAB)

    k_req    = max(1, min(12, int(settings.raster_max_colors)))
    k        = k_req + (1 if settings.raster_ignore_white else 0)
    chroma_w = max(0.5, min(3.0, float(settings.colour_chroma_weight)))

    pixels_lab       = lab.reshape((-1, 3)).astype(np.float32)
    pixels_lab[:, 1] = 128.0 + (pixels_lab[:, 1] - 128.0) * chroma_w
    pixels_lab[:, 2] = 128.0 + (pixels_lab[:, 2] - 128.0) * chroma_w

    criteria               = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1.0)
    _, labels, centers_lab = cv2.kmeans(pixels_lab, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)

    # Un-weight a/b centers back to true CIELAB before converting to RGB swatches.
    centers_lab[:, 1] = 128.0 + (centers_lab[:, 1] - 128.0) / chroma_w
    centers_lab[:, 2] = 128.0 + (centers_lab[:, 2] - 128.0) / chroma_w

    labels_2d      = labels.reshape(rgb.shape[:2])
    centers_lab_u8 = np.clip(np.round(centers_lab), 0, 255).astype(np.uint8).reshape((1, k, 3))
    centers_rgb    = cv2.cvtColor(centers_lab_u8, cv2.COLOR_LAB2RGB).reshape((k, 3))
    kernel         = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    white_lim      = float(settings.raster_white_threshold) / 255.0
    not_wall       = cv2.bitwise_not(cv2.dilate(ink_mask, np.ones((3, 3), np.uint8), iterations=1)) if ink_mask is not None else None

    layers: List[ColourLayer] = []
    for cluster_idx in range(k):
        rgb_t = (int(centers_rgb[cluster_idx][0]), int(centers_rgb[cluster_idx][1]), int(centers_rgb[cluster_idx][2]))
        if settings.raster_ignore_white and _rgb_luminance(rgb_t) >= white_lim:
            continue

        mask = (labels_2d == cluster_idx).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        if not_wall is not None:
            mask = cv2.bitwise_and(mask, not_wall)

        layer = _mask_to_layer(mask, rgb_t, settings, keep_outlines=keep_outlines)
        if layer is not None:
            layers.append(layer)

    layers.sort(key=lambda lyr: lyr.luminance(), reverse=True)
    return layers[:k_req]
