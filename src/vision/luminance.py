# @author Alexey Ivanov
"""True pixel luminance measurement, physical greyscale spacing, bright-line suppression, and Deep Blacks."""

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


def normalize_foreground_luminance(
    rgb: np.ndarray,
    fg_mask: Optional[np.ndarray] = None,
    white_cutoff: int = 238,
) -> Tuple[np.ndarray, np.ndarray]:
    """Run CLAHE + 2%-98% stretch strictly over foreground pixels, setting background to 1.0."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) if rgb.ndim == 3 else rgb.copy()
    if fg_mask is None:
        fg_mask = (gray < int(white_cutoff)).astype(np.uint8) * 255

    fg_bool = fg_mask > 0
    fg_vals = gray[fg_bool]
    if fg_vals.size < 16:
        norm = np.clip(gray.astype(np.float32) / 255.0, 0.0, 1.0)
        norm[~fg_bool] = 1.0
        return norm, fg_mask

    # Fill background with foreground median before CLAHE so white borders do not crush tiles.
    filled = gray.copy()
    filled[~fg_bool] = int(np.median(fg_vals))
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    local = clahe.apply(filled)
    blended = 0.55 * local.astype(np.float32) + 0.45 * gray.astype(np.float32)

    lo, hi = np.percentile(blended[fg_bool], [2.0, 98.0])
    span = max(8.0, float(hi - lo))
    norm = np.clip((blended - float(lo)) / span, 0.0, 1.0).astype(np.float32)
    norm[~fg_bool] = 1.0
    return norm, fg_mask


def apply_foreground_luminance_to_rgb(
    rgb: np.ndarray, fg_luma: np.ndarray, fg_mask: np.ndarray
) -> np.ndarray:
    """Apply normalized foreground luminance onto RGB while keeping background pure white."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    l_chan = np.clip(np.round(fg_luma * 255.0), 0, 255).astype(np.uint8)
    lab[:, :, 0] = np.where(fg_mask > 0, l_chan, 255)
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    out[fg_mask == 0] = (255, 255, 255)
    return out


def weighted_rgb_to_gray_f32(
    rgb: np.ndarray,
    r_weight: float = 0.299,
    g_weight: float = 0.587,
    b_weight: float = 0.114,
    normalize: bool = True,
) -> np.ndarray:
    """Convert RGB image to float32 grayscale [0..255] using configurable channel weights."""
    if rgb.ndim == 2:
        return np.clip(rgb.astype(np.float32), 0.0, 255.0)
    rw = max(0.0, float(r_weight))
    gw = max(0.0, float(g_weight))
    bw = max(0.0, float(b_weight))
    total = rw + gw + bw
    if normalize:
        if total <= 1e-6:
            rw, gw, bw = 0.299, 0.587, 0.114
        else:
            rw, gw, bw = rw / total, gw / total, bw / total
    return np.clip(
        rgb[:, :, 0].astype(np.float32) * rw
        + rgb[:, :, 1].astype(np.float32) * gw
        + rgb[:, :, 2].astype(np.float32) * bw,
        0.0,
        255.0,
    )


def preprocess_art_luminance(
    rgb: np.ndarray,
    settings: PlotterSettings,
    fg_mask: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Build (processed_luma, raw_luma) with RGB weights, CLAHE, unsharp mask, and shadow lift."""
    raw_f = weighted_rgb_to_gray_f32(
        rgb,
        r_weight=settings.art_r_weight,
        g_weight=settings.art_g_weight,
        b_weight=settings.art_b_weight,
        normalize=False,
    )
    raw_luma = (raw_f / 255.0).astype(np.float32)
    raw_u8 = np.clip(np.round(raw_f), 0, 255).astype(np.uint8)

    if fg_mask is not None:
        luma, _ = normalize_foreground_luminance(raw_u8, fg_mask, settings.raster_white_threshold)
    elif settings.art_clahe_enabled:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        local = clahe.apply(raw_u8).astype(np.float32)
        luma = np.clip((0.55 * local + 0.45 * raw_f) / 255.0, 0.0, 1.0).astype(np.float32)
    else:
        luma = raw_luma.copy()

    unsharp = max(0.0, min(1.5, float(settings.art_unsharp_amount)))
    if unsharp > 0.0:
        blur = cv2.GaussianBlur(luma, (0, 0), 1.8)
        luma = np.clip(luma + unsharp * (luma - blur), 0.0, 1.0).astype(np.float32)

    lift = max(0.0, min(0.5, float(settings.art_shadow_lift)))
    if lift > 0.0:
        # Lift dark midtones away from 100% saturation while keeping true blacks (<0.05) deep.
        lifted = np.power(np.clip(luma, 1e-4, 1.0), 1.0 - 0.65 * lift)
        luma = np.where(luma > 0.05, lifted, luma).astype(np.float32)

    white_norm = max(0.05, float(settings.raster_white_threshold) / 255.0)
    luma[raw_luma >= white_norm] = 1.0
    if fg_mask is not None:
        luma[fg_mask == 0] = 1.0
    return luma, raw_luma


def suppress_bright_lines(
    edge_mask: np.ndarray,
    rgb_or_gray: np.ndarray,
    strength: float,
) -> np.ndarray:
    """Drop weak edge pixels inside bright areas using a smooth local luminance map."""
    s = max(0.0, min(1.0, float(strength)))
    if s <= 0.0 or int(edge_mask.sum()) == 0:
        return edge_mask

    gray = cv2.cvtColor(rgb_or_gray, cv2.COLOR_RGB2GRAY) if rgb_or_gray.ndim == 3 else rgb_or_gray
    eh, ew = edge_mask.shape[:2]
    if gray.shape[:2] != (eh, ew):
        gray = cv2.resize(gray, (ew, eh), interpolation=cv2.INTER_CUBIC)

    # Smooth local luminance measures regional lightness rather than single-pixel noise.
    local_lum = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 5.0)
    gx        = cv2.Scharr(gray, cv2.CV_32F, 1, 0)
    gy        = cv2.Scharr(gray, cv2.CV_32F, 0, 1)
    grad      = cv2.magnitude(gx, gy)

    out          = edge_mask.copy()
    bright_zone  = local_lum > 175.0
    very_bright  = local_lum > 215.0
    weak_bright  = bright_zone & (grad < (110.0 + 190.0 * s))
    weak_white   = very_bright & (grad < (240.0 + 160.0 * s))
    out[weak_bright | weak_white] = 0
    return out


def compute_physical_spacing(
    mean_lum: float, settings: PlotterSettings, mode: str, spacing_scale: float = 1.0
) -> Tuple[bool, float]:
    """Compute continuous physical ink-coverage spacing from mean_luminance and pen_tip_mm."""
    lum        = max(0.0, min(1.0, float(mean_lum)))
    white_norm = min(0.85, max(0.60, float(settings.raster_white_threshold) / 255.0))
    if lum >= white_norm:
        return False, 4.5

    gamma    = max(0.60, min(2.00, float(settings.tonal_gamma)))
    pen_tip  = max(0.15, min(1.20, float(settings.pen_tip_mm)))
    density  = max(0.30, min(3.00, float(settings.shading_density_scale)))
    darkness = max(0.0, min(0.95, (1.0 - lum) ** gamma))

    target = (pen_tip / max(darkness, 0.08)) / density
    target = max(0.25, min(4.50, target * max(0.5, float(spacing_scale))))

    if lum < 0.35:
        dark_cap = max(0.25, min(1.50, float(settings.dark_fill_spacing_mm)))
        target   = max(0.25, min(target, (dark_cap * max(0.5, float(spacing_scale))) / density))

    if mode == SHADING_CROSS and darkness > 0.70:
        target = max(0.25, target * 1.85)

    return True, target


def apply_luminance_density(
    layer: ColourLayer, settings: Optional[PlotterSettings] = None, keep_mode: bool = False
) -> None:
    """Configure layer shading mode for Auto Luminance Density; spacing is computed live on Slice."""
    lum        = layer.effective_luminance()
    white_norm = min(0.85, max(0.60, float(settings.raster_white_threshold) / 255.0)) if settings is not None else 0.85
    if lum >= white_norm:
        layer.shading_enabled = False
        return

    layer.shading_enabled = True
    if not keep_mode:
        layer.shading_mode = SHADING_CROSS if lum < 0.22 else SHADING_SERPENTINE
    # Leave spacing_mm=None so pen_tip_mm, tonal_gamma, density, and dark_fill_spacing apply live.
    layer.spacing_mm = None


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
    rgb: np.ndarray,
    settings: PlotterSettings,
    start_rid: int = 1,
    r_weight: float = 0.299,
    g_weight: float = 0.587,
    b_weight: float = 0.114,
) -> Tuple[Optional[ColourLayer], Optional[np.ndarray]]:
    """Extract pitch-black pixels (< black_fill_cutoff) into a cross-hatch layer + mask."""
    from src.vision.cel_color import _region_pole

    gray_f   = weighted_rgb_to_gray_f32(rgb, r_weight=r_weight, g_weight=g_weight, b_weight=b_weight, normalize=True)
    raw_gray = np.clip(np.round(gray_f), 0, 255).astype(np.uint8)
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
        spacing_mm=None if settings.auto_luminance_density else float(settings.dark_fill_spacing_mm),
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
