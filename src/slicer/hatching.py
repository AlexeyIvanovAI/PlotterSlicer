"""Polygon shading and hatching engine using shapely."""

import math
from typing import List, Tuple

from shapely import affinity
from shapely.geometry import GeometryCollection, LineString, MultiLineString, Polygon

from src.core.settings import (
    SHADING_CROSS,
    SHADING_SERPENTINE,
    SHADING_SQUIGGLE,
    SHADING_STANDARD,
    ColourLayer,
    FilledRegion,
    PlotterSettings,
    Point2D,
    Polyline,
)


def _extract_linestrings(geom) -> List[LineString]:
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if len(geom.coords) >= 2 else []
    if isinstance(geom, MultiLineString):
        return [g for g in geom.geoms if len(g.coords) >= 2]
    if isinstance(geom, GeometryCollection):
        out: List[LineString] = []
        for g in geom.geoms:
            out.extend(_extract_linestrings(g))
        return out
    return []


def _modulate_segment(
    p0: Point2D,
    p1: Point2D,
    amp: float,
    wavelength: float,
    phase_sign: float = 1.0,
) -> List[Point2D]:
    """Subdivide a horizontal scanline segment with a smooth sine wave, tapered at ends."""
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 0.4 or amp <= 0.0:
        return [p0, p1]

    step = max(0.35, wavelength / 4.0)
    num_steps = max(2, int(math.ceil(length / step)))
    pts: List[Point2D] = [p0]
    for i in range(1, num_steps):
        t = i / float(num_steps)
        dist = t * length
        # Taper amplitude smoothly over the first/last 0.4 mm so wave stays inside boundary.
        edge_dist = min(dist, length - dist)
        taper = min(1.0, edge_dist / max(0.35, amp))
        offset_y = phase_sign * amp * taper * math.sin(2.0 * math.pi * dist / wavelength)
        pts.append((p0[0] + dx * t, p0[1] + dy * t + offset_y))
    pts.append(p1)
    return pts


def _scanline_segments(rotated: Polygon, spacing: float) -> List[List[Tuple[Point2D, Point2D]]]:
    """Slice a rotated polygon into horizontal scanline segment rows."""
    min_x, min_y, max_x, max_y = rotated.bounds
    if max_y - min_y < spacing * 0.5:
        return []

    rows: List[List[Tuple[Point2D, Point2D]]] = []
    y = min_y + spacing * 0.5
    reverse = False
    while y < max_y:
        scan = LineString([(min_x - 1.0, y), (max_x + 1.0, y)])
        clipped = rotated.intersection(scan)
        segs = _extract_linestrings(clipped)
        if reverse:
            segs.reverse()
        row: List[Tuple[Point2D, Point2D]] = []
        for seg in segs:
            coords = list(seg.coords)
            if reverse:
                coords.reverse()
            p0 = (float(coords[0][0]), float(coords[0][1]))
            p1 = (float(coords[-1][0]), float(coords[-1][1]))
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) >= 0.1:
                row.append((p0, p1))
        if row:
            rows.append(row)
        reverse = not reverse
        y += spacing
    return rows


def _rotate_points(pts: List[Point2D], angle_deg: float) -> List[Point2D]:
    if abs(angle_deg) < 1e-6:
        return pts
    rad = math.radians(angle_deg)
    ca = math.cos(rad)
    sa = math.sin(rad)
    return [(x * ca - y * sa, x * sa + y * ca) for x, y in pts]


def _hatch_standard(poly: Polygon, spacing: float, angle_deg: float) -> List[Polyline]:
    rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
    rows = _scanline_segments(rotated, spacing)
    out: List[Polyline] = []
    for row in rows:
        for p0, p1 in row:
            out.append(
                Polyline(
                    points=_rotate_points([p0, p1], angle_deg),
                    is_hatch=True,
                    is_closed=False,
                )
            )
    return out


def _hatch_continuous(
    poly: Polygon,
    spacing: float,
    angle_deg: float,
    squiggle: bool = False,
    amp_override: float = 0.0,
    freq_override: float = 0.0,
) -> List[Polyline]:
    """Generate serpentine or squiggle shading keeping pen down across adjacent scanlines."""
    rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
    rows = _scanline_segments(rotated, spacing)
    if not rows:
        return []

    safe_poly = rotated.buffer(0.08)
    max_connect = max(2.5 * spacing, 2.0)
    amp = amp_override if amp_override > 0.0 else min(0.45 * spacing, 0.65)
    wavelength = (
        max(0.6, 1.0 / freq_override) if freq_override > 0.0 else max(0.8, 2.0 * spacing)
    )

    chains: List[List[Point2D]] = []
    phase = 1.0

    for row in rows:
        for p0, p1 in row:
            seg_pts = (
                _modulate_segment(p0, p1, amp, wavelength, phase)
                if squiggle
                else [p0, p1]
            )
            phase = -phase

            # Attach to the closest open chain if the connector stays inside the polygon.
            best_idx = -1
            best_dist = float("inf")
            for idx, ch in enumerate(chains):
                d = math.hypot(p0[0] - ch[-1][0], p0[1] - ch[-1][1])
                if d <= max_connect and d < best_dist:
                    if d < 0.05 or safe_poly.covers(LineString([ch[-1], p0])):
                        best_dist = d
                        best_idx = idx

            if best_idx >= 0:
                chains[best_idx].extend(seg_pts)
            else:
                chains.append(list(seg_pts))

    return [
        Polyline(
            points=_rotate_points(ch, angle_deg),
            is_hatch=True,
            is_closed=False,
        )
        for ch in chains
        if len(ch) >= 2
    ]


def _hatch_polygon(
    poly: Polygon,
    spacing_mm: float,
    angle_deg: float,
    mode: str = SHADING_STANDARD,
    amp_override: float = 0.0,
    freq_override: float = 0.0,
) -> List[Polyline]:
    if poly.is_empty or poly.area < 0.25:
        return []
    spacing = max(0.2, float(spacing_mm))

    if mode == SHADING_SQUIGGLE:
        return _hatch_continuous(
            poly,
            spacing,
            angle_deg,
            squiggle=True,
            amp_override=amp_override,
            freq_override=freq_override,
        )
    if mode == SHADING_SERPENTINE:
        return _hatch_continuous(poly, spacing, angle_deg, squiggle=False)
    if mode == SHADING_CROSS:
        out = _hatch_continuous(poly, spacing, angle_deg, squiggle=False)
        out.extend(_hatch_continuous(poly, spacing, angle_deg + 90.0, squiggle=False))
        return out
    return _hatch_standard(poly, spacing, angle_deg)


def _region_to_polygon(region: FilledRegion) -> Polygon:
    holes = [h for h in region.holes if len(h) >= 3]
    poly = Polygon(region.exterior, holes)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly


def generate_layer_hatches(
    layer: ColourLayer, settings: PlotterSettings, single_layer: bool = False
) -> List[Polyline]:
    """Generate shaded/hatched polylines for all filled regions in a ColourLayer."""
    if not settings.hatch_enabled or not layer.shading_enabled or not layer.regions:
        return []

    mode = settings.shading_mode
    if settings.cross_hatch and mode == SHADING_STANDARD:
        mode = SHADING_CROSS

    hatches: List[Polyline] = []
    for reg in layer.regions:
        if len(reg.exterior) < 3:
            continue
        geom = _region_to_polygon(reg)
        polys = [geom] if isinstance(geom, Polygon) else [
            g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)
        ]
        for poly in polys:
            hatches.extend(
                _hatch_polygon(
                    poly,
                    settings.hatch_spacing_mm,
                    settings.hatch_angle_deg,
                    mode=mode,
                    amp_override=settings.squiggle_amp_mm,
                    freq_override=settings.squiggle_freq,
                )
            )
    return hatches
