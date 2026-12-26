# @author Alexey Ivanov
"""Built-in shading pattern strategies registered into DEFAULT_PATTERN_REGISTRY."""

import math
from typing import List, Tuple

from shapely import affinity
from shapely.geometry import GeometryCollection, LineString, MultiLineString, Polygon

from src.core.settings import (
    SHADING_CROSS,
    SHADING_SERPENTINE,
    SHADING_SOLID,
    SHADING_SQUIGGLE,
    SHADING_STANDARD,
    PlotterSettings,
    Point2D,
    Polyline,
)
from src.slicer.patterns.base import PatternRegistry, ShadingPattern


def _extract_linestrings(geom) -> List[LineString]:
    if geom.is_empty: return []
    if isinstance(geom, LineString): return [geom] if len(geom.coords) >= 2 else []
    if isinstance(geom, MultiLineString): return [g for g in geom.geoms if len(g.coords) >= 2]
    if isinstance(geom, GeometryCollection):
        out: List[LineString] = []
        for g in geom.geoms:
            out.extend(_extract_linestrings(g))
        return out
    return []


def _rotate_points(pts: List[Point2D], angle_deg: float) -> List[Point2D]:
    if abs(angle_deg) < 1e-6: return pts
    rad = math.radians(angle_deg)
    ca  = math.cos(rad)
    sa  = math.sin(rad)
    return [(x * ca - y * sa, x * sa + y * ca) for x, y in pts]


def _segments_to_endpoints(segs: List[LineString], reverse: bool) -> List[Tuple[Point2D, Point2D]]:
    row: List[Tuple[Point2D, Point2D]] = []
    for seg in segs:
        coords = list(seg.coords)
        if reverse:
            coords.reverse()
        p0 = (float(coords[0][0]), float(coords[0][1]))
        p1 = (float(coords[-1][0]), float(coords[-1][1]))
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) >= 0.1:
            row.append((p0, p1))
    return row


def _scanline_segments(rotated: Polygon, spacing: float) -> List[List[Tuple[Point2D, Point2D]]]:
    min_x, min_y, max_x, max_y = rotated.bounds
    if max_y - min_y < spacing * 0.5: return []

    rows: List[List[Tuple[Point2D, Point2D]]] = []
    y       = min_y + spacing * 0.5
    reverse = False
    while y < max_y:
        scan    = LineString([(min_x - 1.0, y), (max_x + 1.0, y)])
        segs    = _extract_linestrings(rotated.intersection(scan))
        if reverse: segs.reverse()
        row = _segments_to_endpoints(segs, reverse)
        if row: rows.append(row)
        reverse = not reverse
        y += spacing
    return rows


def _modulate_segment(
    p0: Point2D, p1: Point2D, amp: float, wavelength: float, phase_sign: float
) -> List[Point2D]:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 0.4 or amp <= 0.0: return [p0, p1]

    step      = max(0.35, wavelength / 4.0)
    num_steps = max(2, int(math.ceil(length / step)))
    pts: List[Point2D] = [p0]
    for i in range(1, num_steps):
        t         = i / float(num_steps)
        dist      = t * length
        edge_dist = min(dist, length - dist)
        taper     = min(1.0, edge_dist / max(0.6, amp * 1.8))
        offset_y  = phase_sign * amp * taper * math.sin(2.0 * math.pi * dist / wavelength)
        pts.append((p0[0] + dx * t, p0[1] + dy * t + offset_y))
    pts.append(p1)
    return pts


def _find_attachable_chain(
    chains: List[List[Point2D]], target: Point2D, max_connect: float, safe_poly: Polygon
) -> int:
    best_idx  = -1
    best_dist = float("inf")
    for idx, ch in enumerate(chains):
        d = math.hypot(target[0] - ch[-1][0], target[1] - ch[-1][1])
        if d > max_connect or d >= best_dist: continue
        if d < 0.05 or safe_poly.covers(LineString([ch[-1], target])):
            best_dist = d
            best_idx  = idx
    return best_idx


def _clip_chain_to_poly(chain: List[Point2D], rotated_poly: Polygon, angle_deg: float) -> List[Polyline]:
    if len(chain) < 2: return []
    segs = _extract_linestrings(rotated_poly.intersection(LineString(chain)))
    return [
        Polyline(points=_rotate_points([(float(x), float(y)) for x, y in s.coords], angle_deg), is_hatch=True)
        for s in segs
        if len(s.coords) >= 2
    ]


class StandardHatchPattern(ShadingPattern):
    pattern_id   = SHADING_STANDARD
    display_name = "Standard Hatch"

    def generate(self, poly, spacing_mm, angle_deg, settings) -> List[Polyline]:
        rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
        rows    = _scanline_segments(rotated, max(0.2, float(spacing_mm)))
        out: List[Polyline] = []
        for row in rows:
            for p0, p1 in row:
                out.append(Polyline(points=_rotate_points([p0, p1], angle_deg), is_hatch=True))
        return out


class SerpentineHatchPattern(ShadingPattern):
    pattern_id   = SHADING_SERPENTINE
    display_name = "Serpentine Hatch"

    def __init__(self, squiggle: bool = False):
        self._squiggle = squiggle

    def generate(self, poly, spacing_mm, angle_deg, settings) -> List[Polyline]:
        spacing = max(0.2, float(spacing_mm))
        rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
        rows    = _scanline_segments(rotated, spacing)
        if not rows: return []

        safe_poly   = rotated.buffer(0.08)
        max_connect = max(2.5 * spacing, 2.0)
        amp_ov      = float(settings.squiggle_amp_mm)
        freq_ov     = float(settings.squiggle_freq)
        amp         = amp_ov if amp_ov > 0.0 else min(0.45 * spacing, 0.65)
        wavelength  = max(0.6, 1.0 / freq_ov) if freq_ov > 0.0 else max(0.8, 2.0 * spacing)

        chains: List[List[Point2D]] = []
        phase = 1.0
        for row in rows:
            for p0, p1 in row:
                seg_pts = _modulate_segment(p0, p1, amp, wavelength, phase) if self._squiggle else [p0, p1]
                phase   = -phase
                idx     = _find_attachable_chain(chains, p0, max_connect, safe_poly)
                if idx >= 0:
                    chains[idx].extend(seg_pts)
                else:
                    chains.append(list(seg_pts))

        out: List[Polyline] = []
        clip_poly = rotated.buffer(0.01)
        for ch in chains:
            out.extend(_clip_chain_to_poly(ch, clip_poly, angle_deg))
        return out


class ContinuousSquigglePattern(SerpentineHatchPattern):
    pattern_id   = SHADING_SQUIGGLE
    display_name = "Continuous Squiggle"

    def __init__(self):
        super().__init__(squiggle=True)


class CrossHatchPattern(SerpentineHatchPattern):
    pattern_id   = SHADING_CROSS
    display_name = "Cross-Hatch"

    def __init__(self):
        super().__init__(squiggle=False)

    def generate(self, poly, spacing_mm, angle_deg, settings) -> List[Polyline]:
        out = super().generate(poly, spacing_mm, angle_deg, settings)
        out.extend(super().generate(poly, spacing_mm, angle_deg + 90.0, settings))
        return out


class SolidFillPattern(SerpentineHatchPattern):
    pattern_id   = SHADING_SOLID
    display_name = "Solid / Concentric"

    def __init__(self):
        super().__init__(squiggle=False)

    def generate(self, poly, spacing_mm, angle_deg, settings) -> List[Polyline]:
        tight = max(0.25, min(float(spacing_mm), 0.35))
        return super().generate(poly, tight, angle_deg, settings)


DEFAULT_PATTERN_REGISTRY = PatternRegistry()
DEFAULT_PATTERN_REGISTRY.register(ContinuousSquigglePattern())
DEFAULT_PATTERN_REGISTRY.register(SerpentineHatchPattern())
DEFAULT_PATTERN_REGISTRY.register(StandardHatchPattern())
DEFAULT_PATTERN_REGISTRY.register(CrossHatchPattern())
DEFAULT_PATTERN_REGISTRY.register(SolidFillPattern())
