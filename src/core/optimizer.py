# @author Alexey Ivanov
"""Coordinate scaling, Y-axis inversion, and nearest-neighbor path optimization."""

import math
from typing import List, Optional, Tuple

from shapely.geometry import GeometryCollection, LineString, MultiLineString, Polygon, box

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
        if x < min_x: min_x = x
        if y < min_y: min_y = y
        if x > max_x: max_x = x
        if y > max_y: max_y = y
    return (min_x, min_y, max_x, max_y) if found else None


def transform_layers_to_bed(
    layers: List[ColourLayer], settings: PlotterSettings
) -> Tuple[List[ColourLayer], Optional[Tuple[float, float, float, float]]]:
    """Scale layers uniformly, place at artwork center, and invert Y to bed mm."""
    bounds = compute_bounds(layers)
    if bounds is None:
        return [], None

    min_x, min_y, max_x, max_y = bounds
    src_w = max(max_x - min_x, 1e-6)
    src_h = max(max_y - min_y, 1e-6)
    _bx, _by, bw, bh = settings.boundary_rect()
    scale = settings.art_scale_override if settings.art_scale_override is not None else min(bw / src_w, bh / src_h)

    src_cx = (min_x + max_x) / 2.0
    src_cy = (min_y + max_y) / 2.0
    bcx, bcy = settings.boundary_center()
    art_cx = settings.art_center_x_mm if settings.art_center_x_mm is not None else bcx
    art_cy = settings.art_center_y_mm if settings.art_center_y_mm is not None else bcy

    def map_pt(pt: Point2D) -> Point2D:
        # Invert Y so image/SVG top-down coordinates match printer bottom-left origin.
        return (art_cx + (pt[0] - src_cx) * scale, art_cy - (pt[1] - src_cy) * scale)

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
                z_index=reg.z_index,
                region_id=reg.region_id,
                center=map_pt(reg.center) if reg.center is not None else None,
                radius=reg.radius * scale,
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
                shading_mode=layer.shading_mode,
                spacing_mm=layer.spacing_mm,
                angle_deg=layer.angle_deg,
                draw_outlines=layer.draw_outlines,
                mean_luminance=layer.mean_luminance,
                outlines=new_outlines,
                regions=new_regions,
                hatches=[],
            )
        )

    return out_layers, compute_bounds(out_layers)


def _clip_line_geom(geom, poly: Polyline) -> List[Polyline]:
    if geom.is_empty: return []
    if isinstance(geom, LineString):
        pts = [(float(x), float(y)) for x, y in geom.coords]
        return [Polyline(points=pts, is_hatch=poly.is_hatch, is_closed=False, z_override=poly.z_override, feed_override=poly.feed_override)] if len(pts) >= 2 else []
    if isinstance(geom, (MultiLineString, GeometryCollection)):
        out: List[Polyline] = []
        for part in geom.geoms:
            out.extend(_clip_line_geom(part, poly))
        return out
    return []


def _clip_poly_geom(geom, z_index: int) -> List[FilledRegion]:
    if geom.is_empty: return []
    if isinstance(geom, Polygon):
        ext = [(float(x), float(y)) for x, y in geom.exterior.coords]
        if len(ext) < 4: return []
        holes = [[(float(x), float(y)) for x, y in r.coords] for r in geom.interiors if len(r.coords) >= 4]
        return [FilledRegion(exterior=ext, holes=holes, z_index=z_index)]
    if hasattr(geom, "geoms"):
        out: List[FilledRegion] = []
        for part in geom.geoms:
            out.extend(_clip_poly_geom(part, z_index))
        return out
    return []


def clip_layers_to_boundary(
    layers: List[ColourLayer], settings: PlotterSettings
) -> List[ColourLayer]:
    """Strictly clip all outlines, filled regions, and hatches to settings.boundary_rect()."""
    bx, by, bw, bh = settings.boundary_rect()
    clip_box       = box(bx, by, bx + bw, by + bh)
    out: List[ColourLayer] = []

    for layer in layers:
        c_outlines: List[Polyline] = []
        for poly in layer.outlines:
            if len(poly.points) < 2: continue
            c_outlines.extend(_clip_line_geom(clip_box.intersection(LineString(poly.points)), poly))

        c_regions: List[FilledRegion] = []
        for reg in layer.regions:
            if len(reg.exterior) < 3: continue
            pg = Polygon(reg.exterior, [h for h in reg.holes if len(h) >= 3])
            if not pg.is_valid: pg = pg.buffer(0)
            c_regions.extend(_clip_poly_geom(clip_box.intersection(pg), reg.z_index))

        c_hatches: List[Polyline] = []
        for poly in layer.hatches:
            if len(poly.points) < 2: continue
            c_hatches.extend(_clip_line_geom(clip_box.intersection(LineString(poly.points)), poly))

        out.append(
            ColourLayer(
                name=layer.name,
                hex_color=layer.hex_color,
                enabled=layer.enabled,
                shading_enabled=layer.shading_enabled,
                spacing_scale=layer.spacing_scale,
                shading_mode=layer.shading_mode,
                spacing_mm=layer.spacing_mm,
                angle_deg=layer.angle_deg,
                draw_outlines=layer.draw_outlines,
                mean_luminance=layer.mean_luminance,
                outlines=c_outlines,
                regions=c_regions,
                hatches=c_hatches,
            )
        )
    return out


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
