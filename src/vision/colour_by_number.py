# @author Alexey Ivanov
"""Colour-by-Number vectorizer: auto-palette, distance-transform centers, and single-stroke digits."""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from src.core.optimizer import clip_layers_to_boundary, compute_bounds, optimize_polylines
from src.core.settings import (
    CBN_MODE_COLOURING_PAGE,
    ColourLayer,
    FilledRegion,
    PlotJob,
    PlotterSettings,
    Point2D,
    Polyline,
)
from src.slicer.hatching import generate_layer_hatches
from src.vision.cel_color import _chaikin_smooth_closed
from src.vision.potrace_vectorizer import extract_potrace_line_art_and_mask, is_potrace_available
from src.vision.stick_font import render_number_strokes


@dataclass
class CbnPaletteEntry:
    index:       int
    hex_color:   str
    name:        str
    enabled:     bool          = True
    merged_into: Optional[int] = None


@dataclass
class CbnRegion:
    region_id: int
    color_idx: int
    exterior:  List[Point2D]
    holes:     List[List[Point2D]] = field(default_factory=list)
    center:    Point2D             = (0.0, 0.0)
    radius:    float               = 0.0


@dataclass
class CbnDocument:
    source_path: str
    width:       float
    height:      float
    palette:     List[CbnPaletteEntry]   = field(default_factory=list)
    regions:     List[CbnRegion]         = field(default_factory=list)
    line_art:    Optional[ColourLayer]   = None


def describe_hex_color(hex_color: str) -> str:
    """Return a short human-readable colour name from an RGB hex string."""
    hx = hex_color.lstrip("#")
    if len(hx) != 6: return "Unknown"
    r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    hsv     = cv2.cvtColor(np.uint8([[[r, g, b]]]), cv2.COLOR_RGB2HSV)[0][0]
    h, s, v = int(hsv[0]) * 2, int(hsv[1]), int(hsv[2])

    if v < 55: return "Charcoal"
    if s < 35:
        if v > 205: return "Light Grey"
        return "Warm Grey" if r > b + 8 else "Cool Grey"
    if h < 18 or h >= 340: return "Crimson" if v < 160 else "Coral Red"
    if h < 42:  return "Sand" if s < 110 and v > 170 else "Warm Orange"
    if h < 68:  return "Mustard" if v < 170 else "Golden Yellow"
    if h < 155: return "Sage Green" if s < 110 else "Forest Green"
    if h < 195: return "Teal"
    if h < 245: return "Sky Blue" if v > 175 else "Slate Blue"
    if h < 290: return "Indigo"
    return "Plum"


def recommend_color_count(lab_img: np.ndarray) -> int:
    """Analyze LAB colour distribution via elbow curvature to pick optimal X in 4..10."""
    small  = cv2.resize(lab_img, (160, 160), interpolation=cv2.INTER_AREA)
    pixels = small.reshape((-1, 3)).astype(np.float32)
    crit   = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 2.0)

    inertias: List[float] = []
    ks = list(range(3, 11))
    for k in ks:
        ret, _, _ = cv2.kmeans(pixels, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
        inertias.append(float(ret))

    # Pick k with strongest relative drop before diminishing returns.
    best_k     = 6
    best_score = -1.0
    for i in range(1, len(ks) - 1):
        drop_prev = inertias[i - 1] - inertias[i]
        drop_next = inertias[i] - inertias[i + 1]
        ratio     = drop_prev / max(1.0, drop_next)
        if ratio > best_score and 4 <= ks[i] <= 9:
            best_score = ratio
            best_k     = ks[i]
    return best_k


def _contour_to_pts(cnt: np.ndarray, eps: float) -> List[Point2D]:
    approx = cv2.approxPolyDP(cnt, eps, True)
    pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return _chaikin_smooth_closed(pts, iterations=2) if len(pts) >= 4 else pts


def _pole_of_inaccessibility(mask_shape: tuple, ext_cnt: np.ndarray, hole_cnts: List[np.ndarray]) -> Tuple[Point2D, float]:
    """Find the widest interior point using distanceTransform on the filled region mask."""
    reg_mask = np.zeros(mask_shape, dtype=np.uint8)
    cv2.drawContours(reg_mask, [ext_cnt], -1, 255, thickness=-1)
    if hole_cnts:
        cv2.drawContours(reg_mask, hole_cnts, -1, 0, thickness=-1)
    dist   = cv2.distanceTransform(reg_mask, cv2.DIST_L2, 5)
    cy, cx = np.unravel_index(np.argmax(dist), dist.shape)
    return (float(cx), float(cy)), float(dist[cy, cx])


def _collect_holes(
    contours: tuple, hier: np.ndarray, first_child: int, min_hole_area: float, eps: float
) -> Tuple[List[np.ndarray], List[List[Point2D]]]:
    hole_cnts: List[np.ndarray]    = []
    holes:     List[List[Point2D]] = []
    child = first_child
    while child != -1:
        nxt = hier[child][0]
        if cv2.contourArea(contours[child]) >= min_hole_area:
            hp = _contour_to_pts(contours[child], eps)
            if len(hp) >= 4:
                hole_cnts.append(contours[child])
                holes.append(hp)
        child = nxt
    return hole_cnts, holes


def _extract_cluster_regions(
    mask: np.ndarray, color_idx: int, min_area: float, eps: float, start_id: int
) -> List[CbnRegion]:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None: return []

    hier = hierarchy[0]
    out: List[CbnRegion] = []
    rid  = start_id

    for idx in range(len(contours)):
        if hier[idx][3] != -1: continue
        if cv2.contourArea(contours[idx]) < min_area: continue

        ext_pts = _contour_to_pts(contours[idx], eps)
        if len(ext_pts) < 4: continue

        hole_cnts, holes = _collect_holes(contours, hier, hier[idx][2], min_area * 0.5, eps)
        center, radius = _pole_of_inaccessibility(mask.shape, contours[idx], hole_cnts)
        out.append(
            CbnRegion(
                region_id=rid,
                color_idx=color_idx,
                exterior=ext_pts,
                holes=holes,
                center=center,
                radius=radius,
            )
        )
        rid += 1

    return out


def generate_cbn_document(
    rgb: np.ndarray, image_path: str, settings: PlotterSettings, progress_cb=None
) -> CbnDocument:
    """Cluster image into 1..X clean regions, find visual centers, and extract optional line art."""
    if progress_cb: progress_cb(20, "Tracing: Smoothing & LAB (20%)")
    h, w   = rgb.shape[:2]
    bgr    = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    smooth = max(2, min(10, int(settings.raster_smoothing)))
    sm_bgr = cv2.pyrMeanShiftFiltering(bgr, sp=8 + smooth * 2, sr=18 + smooth * 4, maxLevel=1)
    lab    = cv2.cvtColor(sm_bgr, cv2.COLOR_BGR2LAB)

    x_count = recommend_color_count(lab) if settings.cbn_auto_colors else max(2, min(12, int(settings.cbn_color_count)))
    k_total = x_count + (1 if settings.raster_ignore_white else 0)

    if progress_cb: progress_cb(40, "Tracing: Neural Ink (40%)")
    line_art, ink_mask = extract_potrace_line_art_and_mask(rgb, settings) if is_potrace_available() else (None, None)
    not_wall = cv2.bitwise_not(cv2.dilate(ink_mask, np.ones((3, 3), np.uint8), iterations=1)) if ink_mask is not None else None

    if progress_cb: progress_cb(70, "Tracing: Colour Regions (70%)")
    pixels  = lab.reshape((-1, 3)).astype(np.float32)
    crit    = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1.0)
    _, labels, centers_lab = cv2.kmeans(pixels, k_total, None, crit, 3, cv2.KMEANS_PP_CENTERS)

    labels_2d      = labels.reshape((h, w))
    centers_lab_u8 = np.clip(np.round(centers_lab), 0, 255).astype(np.uint8).reshape((1, k_total, 3))
    centers_rgb    = cv2.cvtColor(centers_lab_u8, cv2.COLOR_LAB2RGB).reshape((k_total, 3))

    clusters: List[Tuple[int, str, float]] = []
    white_lim = float(settings.raster_white_threshold)
    for cidx in range(k_total):
        r, g, b = int(centers_rgb[cidx][0]), int(centers_rgb[cidx][1]), int(centers_rgb[cidx][2])
        lum     = 0.2126 * r + 0.7152 * g + 0.0722 * b
        if settings.raster_ignore_white and lum >= white_lim:
            continue
        clusters.append((cidx, f"#{r:02X}{g:02X}{b:02X}", lum))

    clusters.sort(key=lambda item: item[2], reverse=True)
    clusters = clusters[:x_count]

    palette: List[CbnPaletteEntry] = []
    regions: List[CbnRegion]       = []
    kernel   = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    min_area = max(60.0, float(settings.raster_min_area_px))
    next_rid = 1

    for num_idx, (cidx, hx, _lum) in enumerate(clusters, start=1):
        palette.append(CbnPaletteEntry(index=num_idx, hex_color=hx, name=describe_hex_color(hx)))
        mask = (labels_2d == cidx).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        if not_wall is not None:
            mask = cv2.bitwise_and(mask, not_wall)

        extracted = _extract_cluster_regions(mask, num_idx, min_area, settings.raster_simplify_eps, next_rid)
        regions.extend(extracted)
        next_rid += len(extracted)

    if progress_cb: progress_cb(100, "Done (100%)")
    return CbnDocument(
        source_path=image_path,
        width=float(w),
        height=float(h),
        palette=palette,
        regions=regions,
        line_art=line_art,
    )


def _effective_color_idx(doc: CbnDocument, raw_idx: int) -> int:
    if raw_idx <= 0: return 0
    entry = next((p for p in doc.palette if p.index == raw_idx), None)
    if entry is None or not entry.enabled: return 0
    if entry.merged_into is not None and entry.merged_into != raw_idx:
        return _effective_color_idx(doc, entry.merged_into)
    return raw_idx


def _map_to_bed(doc: CbnDocument, settings: PlotterSettings):
    src_w   = max(doc.width, 1.0)
    src_h   = max(doc.height, 1.0)
    _bx, _by, bw, bh = settings.boundary_rect()
    avail_h = bh - (14.0 if settings.cbn_include_legend else 0.0)
    scale   = settings.art_scale_override if settings.art_scale_override is not None else min(bw / src_w, max(20.0, avail_h) / src_h)

    bcx, bcy = settings.boundary_center()
    art_cx   = settings.art_center_x_mm if settings.art_center_x_mm is not None else bcx
    art_cy   = settings.art_center_y_mm if settings.art_center_y_mm is not None else (bcy + (7.0 if settings.cbn_include_legend else 0.0))
    src_cx   = src_w / 2.0
    src_cy   = src_h / 2.0

    def pt(p: Point2D) -> Point2D:
        return (art_cx + (p[0] - src_cx) * scale, art_cy - (p[1] - src_cy) * scale)

    return pt, scale


def _build_legend_polylines(doc: CbnDocument, settings: PlotterSettings) -> List[Polyline]:
    active = [p for p in doc.palette if p.enabled and p.merged_into is None]
    if not active: return []

    bx, by, bw, _bh = settings.boundary_rect()
    cx     = bx + bw / 2.0
    y_bot  = by + 4.0
    step_x = min(18.0, bw / max(1, len(active)))
    start_x = cx - (len(active) - 1) * step_x / 2.0

    out: List[Polyline] = []
    for idx, entry in enumerate(active):
        lx = start_x + idx * step_x
        out.append(Polyline(points=[(lx - 2.5, y_bot - 2.5), (lx + 2.5, y_bot - 2.5), (lx + 2.5, y_bot + 2.5), (lx - 2.5, y_bot + 2.5), (lx - 2.5, y_bot - 2.5)], is_closed=True))
        out.extend(render_number_strokes(entry.index, lx, y_bot + 6.0, height=3.2))
    return out


def _finalize_cbn_layers(
    layers: List[ColourLayer], settings: PlotterSettings, slice_mode: bool, shade_regions: bool
) -> List[ColourLayer]:
    if not slice_mode:
        return layers
    layers = clip_layers_to_boundary(layers, settings)
    for lyr in layers:
        if shade_regions:
            lyr.hatches = generate_layer_hatches(lyr, settings)
        if settings.optimize_paths:
            lyr.outlines = optimize_polylines(lyr.outlines, start=settings.bed_center)
            lyr.hatches  = optimize_polylines(lyr.hatches, start=settings.bed_center)
    return layers


def build_cbn_job(
    doc: CbnDocument, settings: PlotterSettings, slice_mode: bool = True
) -> Tuple[PlotJob, List[Tuple[int, List[Point2D], List[List[Point2D]]]]]:
    """Build a PlotJob from a CbnDocument plus hit-test polygons [(region_id, bed_ext, bed_holes)]."""
    map_pt, scale = _map_to_bed(doc, settings)
    hit_polys: List[Tuple[int, List[Point2D], List[List[Point2D]]]] = []

    if settings.cbn_plot_mode == CBN_MODE_COLOURING_PAGE:
        outlines: List[Polyline] = []
        digits:   List[Polyline] = []

        for reg in doc.regions:
            eff_idx   = _effective_color_idx(doc, reg.color_idx)
            bed_ext   = [map_pt(p) for p in reg.exterior]
            bed_holes = [[map_pt(p) for p in h] for h in reg.holes]
            hit_polys.append((reg.region_id, bed_ext, bed_holes))
            outlines.append(Polyline(points=bed_ext, is_closed=True))
            for h_pts in bed_holes:
                outlines.append(Polyline(points=h_pts, is_closed=True))
            if eff_idx > 0 and reg.radius * scale >= 1.6:
                bx, by  = map_pt(reg.center)
                digit_h = max(2.2, min(6.5, reg.radius * scale * 0.85))
                digits.extend(render_number_strokes(eff_idx, bx, by, digit_h))

        if doc.line_art is not None:
            for poly in doc.line_art.outlines:
                outlines.append(Polyline(points=[map_pt(p) for p in poly.points], is_closed=poly.is_closed))

        if settings.cbn_include_legend:
            digits.extend(_build_legend_polylines(doc, settings))

        outline_lyr = ColourLayer(name="CBN Outlines", hex_color="#111111", shading_enabled=False, outlines=outlines)
        digit_lyr   = ColourLayer(name="CBN Numbers (1-X)", hex_color="#2D5A9E", shading_enabled=False, outlines=digits)
        layers      = _finalize_cbn_layers([outline_lyr, digit_lyr], settings, slice_mode, shade_regions=False)
        return PlotJob(source_path=doc.source_path, layers=layers, bed_bounds=compute_bounds(layers)), hit_polys

    # Multi-Pen Plot Mode: group regions into numbered ColourLayers and shade each.
    layer_map: Dict[int, ColourLayer] = {}
    for entry in doc.palette:
        if entry.enabled and entry.merged_into is None:
            layer_map[entry.index] = ColourLayer(
                name=f"{entry.index} - {entry.name}",
                hex_color=entry.hex_color,
                enabled=True,
                shading_enabled=True,
            )

    for reg in doc.regions:
        eff_idx   = _effective_color_idx(doc, reg.color_idx)
        bed_ext   = [map_pt(p) for p in reg.exterior]
        bed_holes = [[map_pt(p) for p in h] for h in reg.holes]
        hit_polys.append((reg.region_id, bed_ext, bed_holes))
        if eff_idx <= 0 or eff_idx not in layer_map:
            continue
        if doc.line_art is None:
            layer_map[eff_idx].outlines.append(Polyline(points=bed_ext, is_closed=True))
        layer_map[eff_idx].regions.append(FilledRegion(exterior=bed_ext, holes=bed_holes))

    layers = list(layer_map.values())
    if doc.line_art is not None:
        la_outlines = [Polyline(points=[map_pt(p) for p in p.points], is_closed=p.is_closed) for p in doc.line_art.outlines]
        layers.append(ColourLayer(name="Line Art (Black)", hex_color="#111111", shading_enabled=False, outlines=la_outlines))

    layers = _finalize_cbn_layers(layers, settings, slice_mode, shade_regions=True)
    return PlotJob(source_path=doc.source_path, layers=layers, bed_bounds=compute_bounds(layers)), hit_polys
