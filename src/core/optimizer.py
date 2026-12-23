# @author Alexey Ivanov
"""Coordinate scaling, Y-axis inversion, and nearest-neighbor path optimization."""

import math
from typing import List, Optional, Tuple

from .settings import ColourLayer, FilledRegion, PlotterSettings, Point2D, Polyline


def _iter_region_points(reg: FilledRegion):
    yield from reg.exterior
    for hole in reg.holes:
        yield from hole


def _iter_layer_points(layers: List[ColourLayer]):
    for layer in layers:
        for poly in layer.outlines:
            yield from poly.points
        for reg in layer.regions:
            yield from _iter_region_points(reg)


def compute_bounds(layers: List[ColourLayer]) -> Optional[Tuple[float, float, float, float]]:
    """Compute (min_x, min_y, max_x, max_y) across all layers."""
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    found = False
    for x, y in _iter_layer_points(layers):
        found = True
        if x < min_x:
            min_x = x
        if y < min_y:
            min_y = y
        if x > max_x:
            max_x = x
        if y > max_y:
            max_y = y
    if not found:
        return None
    return (min_x, min_y, max_x, max_y)


def transform_layers_to_bed(
    layers: List[ColourLayer], settings: PlotterSettings
) -> Tuple[List[ColourLayer], Optional[Tuple[float, float, float, float]]]:
    """Scale layers uniformly to fit printable area, center on bed, and invert Y."""
    bounds = compute_bounds(layers)
    if bounds is None:
        return [], None

    min_x, min_y, max_x, max_y = bounds
    src_w = max(max_x - min_x, 1e-6)
    src_h = max(max_y - min_y, 1e-6)
    scale = min(settings.print_width_mm / src_w, settings.print_height_mm / src_h)

    src_cx = (min_x + max_x) / 2.0
    src_cy = (min_y + max_y) / 2.0
    bed_cx, bed_cy = settings.bed_center

    def map_pt(pt: Point2D) -> Point2D:
        # Invert Y so image/SVG top-down coordinates match printer bottom-left origin.
        bx = bed_cx + (pt[0] - src_cx) * scale
        by = bed_cy - (pt[1] - src_cy) * scale
        bx = max(0.0, min(settings.bed_width_mm, bx))
        by = max(0.0, min(settings.bed_height_mm, by))
        return (bx, by)

    out_layers: List[ColourLayer] = []
    for layer in layers:
        new_outlines = [
            Polyline(
                points=[map_pt(p) for p in poly.points],
                is_hatch=poly.is_hatch,
                is_closed=poly.is_closed,
            )
            for poly in layer.outlines
            if len(poly.points) >= 2
        ]
        new_regions = [
            FilledRegion(
                exterior=[map_pt(p) for p in reg.exterior],
                holes=[[map_pt(p) for p in h] for h in reg.holes if len(h) >= 3],
            )
            for reg in layer.regions
            if len(reg.exterior) >= 3
        ]
        out_layers.append(
            ColourLayer(
                name=layer.name,
                hex_color=layer.hex_color,
                enabled=layer.enabled,
                shading_enabled=layer.shading_enabled,
                spacing_scale=layer.spacing_scale,
                outlines=new_outlines,
                regions=new_regions,
                hatches=[],
            )
        )

    bed_bounds = compute_bounds(out_layers)
    return out_layers, bed_bounds


def _dist_sq(a: Point2D, b: Point2D) -> float:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return dx * dx + dy * dy


def optimize_polylines(
    polylines: List[Polyline], start: Point2D = (100.0, 100.0)
) -> List[Polyline]:
    """Order polylines using greedy nearest-neighbor, reversing segments when shorter."""
    remaining = [p for p in polylines if len(p.points) >= 2]
    if len(remaining) <= 1:
        return remaining

    ordered: List[Polyline] = []
    cur = start
    while remaining:
        best_idx = 0
        best_dist = float("inf")
        best_rev = False
        for i, poly in enumerate(remaining):
            d_start = _dist_sq(cur, poly.points[0])
            if d_start < best_dist:
                best_dist = d_start
                best_idx = i
                best_rev = False
            d_end = _dist_sq(cur, poly.points[-1])
            if d_end < best_dist:
                best_dist = d_end
                best_idx = i
                best_rev = True
        chosen = remaining.pop(best_idx)
        pts = list(reversed(chosen.points)) if best_rev else chosen.points
        ordered.append(
            Polyline(points=pts, is_hatch=chosen.is_hatch, is_closed=chosen.is_closed)
        )
        cur = pts[-1]
    return ordered


def compute_path_stats(layers: List[ColourLayer]) -> Tuple[float, float, int]:
    """Return (draw_length_mm, travel_length_mm, segment_count) for enabled layers."""
    draw_mm = 0.0
    travel_mm = 0.0
    segments = 0
    cur: Optional[Point2D] = None
    for layer in layers:
        if not layer.enabled:
            continue
        for poly in layer.all_polylines():
            pts = poly.points
            if len(pts) < 2:
                continue
            if cur is not None:
                travel_mm += math.hypot(pts[0][0] - cur[0], pts[0][1] - cur[1])
            for i in range(len(pts) - 1):
                draw_mm += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
                segments += 1
            cur = pts[-1]
    return draw_mm, travel_mm, segments
