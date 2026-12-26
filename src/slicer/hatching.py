# @author Alexey Ivanov
"""Polygon shading and hatching engine using shapely and abc.ABC strategies."""

from abc import ABC, abstractmethod
import math
from typing import Dict, List, Tuple

from shapely import affinity
from shapely.geometry import GeometryCollection, LineString, MultiLineString, Polygon

from src.core.settings import (
    SHADING_CROSS,
    SHADING_SERPENTINE,
    SHADING_SOLID,
    SHADING_SQUIGGLE,
    SHADING_STANDARD,
    ColourLayer,
    FilledRegion,
    PlotterSettings,
    Point2D,
    Polyline,
)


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


def _scanline_segments(rotated: Polygon, spacing: float) -> List[List[Tuple[Point2D, Point2D]]]:
    min_x, min_y, max_x, max_y = rotated.bounds
    if max_y - min_y < spacing * 0.5: return []

    rows: List[List[Tuple[Point2D, Point2D]]] = []
    y       = min_y + spacing * 0.5
    reverse = False

    while y < max_y:
        scan    = LineString([(min_x - 1.0, y), (max_x + 1.0, y)])
        clipped = rotated.intersection(scan)
        segs    = _extract_linestrings(clipped)
        if reverse:
            segs.reverse()
        row = _segments_to_endpoints(segs, reverse)
        if row:
            rows.append(row)
        reverse = not reverse
        y += spacing
    return rows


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


def _modulate_segment(
    p0: Point2D, p1: Point2D, amp: float, wavelength: float, phase_sign: float
) -> List[Point2D]:
    dx     = p1[0] - p0[0]
    dy     = p1[1] - p0[1]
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
        if d > max_connect or d >= best_dist:
            continue
        if d < 0.05 or safe_poly.covers(LineString([ch[-1], target])):
            best_dist = d
            best_idx  = idx
    return best_idx


# ---- Shading Strategy ABC ----

class ShadingStrategy(ABC):
    """Base class for polygon shading strategies."""

    @abstractmethod
    def shade(
        self,
        poly: Polygon,
        spacing: float,
        angle_deg: float,
        amp_override: float = 0.0,
        freq_override: float = 0.0,
    ) -> List[Polyline]:
        pass


class StandardHatchStrategy(ShadingStrategy):
    def shade(self, poly, spacing, angle_deg, amp_override=0.0, freq_override=0.0) -> List[Polyline]:
        rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
        rows    = _scanline_segments(rotated, spacing)
        out: List[Polyline] = []
        for row in rows:
            for p0, p1 in row:
                out.append(Polyline(points=_rotate_points([p0, p1], angle_deg), is_hatch=True))
        return out


def _clip_chain_to_poly(chain: List[Point2D], rotated_poly: Polygon, angle_deg: float) -> List[Polyline]:
    if len(chain) < 2: return []
    clipped = rotated_poly.intersection(LineString(chain))
    segs    = _extract_linestrings(clipped)
    return [
        Polyline(points=_rotate_points([(float(x), float(y)) for x, y in s.coords], angle_deg), is_hatch=True)
        for s in segs
        if len(s.coords) >= 2
    ]


class SerpentineHatchStrategy(ShadingStrategy):
    def __init__(self, squiggle: bool = False):
        self._squiggle = squiggle

    def shade(self, poly, spacing, angle_deg, amp_override=0.0, freq_override=0.0) -> List[Polyline]:
        rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
        rows    = _scanline_segments(rotated, spacing)
        if not rows: return []

        safe_poly   = rotated.buffer(0.08)
        max_connect = max(2.5 * spacing, 2.0)
        amp         = amp_override if amp_override > 0.0 else min(0.45 * spacing, 0.65)
        wavelength  = max(0.6, 1.0 / freq_override) if freq_override > 0.0 else max(0.8, 2.0 * spacing)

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


class ContinuousSquiggleStrategy(SerpentineHatchStrategy):
    def __init__(self):
        super().__init__(squiggle=True)


class CrossHatchStrategy(SerpentineHatchStrategy):
    def __init__(self):
        super().__init__(squiggle=False)

    def shade(self, poly, spacing, angle_deg, amp_override=0.0, freq_override=0.0) -> List[Polyline]:
        out = super().shade(poly, spacing, angle_deg, amp_override, freq_override)
        out.extend(super().shade(poly, spacing, angle_deg + 90.0, amp_override, freq_override))
        return out


_STRATEGIES: Dict[str, ShadingStrategy] = {
    SHADING_SQUIGGLE:   ContinuousSquiggleStrategy(),
    SHADING_SERPENTINE: SerpentineHatchStrategy(squiggle=False),
    SHADING_STANDARD:   StandardHatchStrategy(),
    SHADING_CROSS:      CrossHatchStrategy(),
}


def _hatch_polygon(
    poly: Polygon,
    spacing_mm: float,
    angle_deg: float,
    mode: str = SHADING_STANDARD,
    amp_override: float = 0.0,
    freq_override: float = 0.0,
) -> List[Polyline]:
    if poly.is_empty or poly.area < 0.25: return []
    spacing  = max(0.2, float(spacing_mm))
    strategy = _STRATEGIES.get(mode, _STRATEGIES[SHADING_STANDARD])
    return strategy.shade(poly, spacing, angle_deg, amp_override, freq_override)


def _iter_polygons(geom) -> List[Polygon]:
    if geom.is_empty: return []
    if isinstance(geom, Polygon): return [geom]
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]


def _region_to_inset_polygons(region: FilledRegion, inset_mm: float) -> List[Polygon]:
    if len(region.exterior) < 3: return []
    holes = [h for h in region.holes if len(h) >= 3]
    poly  = Polygon(region.exterior, holes)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if inset_mm > 0.0:
        poly = poly.buffer(-inset_mm)
    return _iter_polygons(poly)


def _resolve_layer_spacing(
    layer: ColourLayer, settings: PlotterSettings, mode: str
) -> Tuple[bool, str, float]:
    """Resolve (enabled, mode, spacing_mm) supporting physical coverage and density scaling."""
    if settings.auto_luminance_density and (layer.spacing_mm is None or layer.spacing_mm <= 0.0):
        from src.vision.luminance import compute_physical_spacing
        ok, spacing_mm = compute_physical_spacing(layer.effective_luminance(), settings, mode)
        if not ok:
            return False, mode, spacing_mm
    else:
        if layer.spacing_mm is not None and layer.spacing_mm > 0.0:
            base = float(layer.spacing_mm)
        else:
            base = float(settings.hatch_spacing_mm) * max(0.3, float(layer.spacing_scale))
        density    = max(0.30, min(3.00, float(settings.shading_density_scale)))
        spacing_mm = max(0.25, base / density)

    if mode == SHADING_SOLID:
        return True, SHADING_SERPENTINE, max(0.25, min(spacing_mm, 0.35))
    return True, mode, max(0.25, spacing_mm)


def generate_layer_hatches(
    layer: ColourLayer, settings: PlotterSettings, single_layer: bool = False
) -> List[Polyline]:
    if not settings.hatch_enabled or not layer.shading_enabled or not layer.regions:
        return []

    mode = layer.shading_mode if layer.shading_mode is not None else settings.shading_mode
    if settings.cross_hatch and mode == SHADING_STANDARD:
        mode = SHADING_CROSS

    ok, mode, spacing_mm = _resolve_layer_spacing(layer, settings, mode)
    if not ok:
        return []

    inset_mm      = max(0.0, float(settings.shading_inset_mm))
    base_angle    = float(layer.angle_deg) if layer.angle_deg is not None else float(settings.hatch_angle_deg)
    angle_offsets = (0.0, 35.0, -35.0, 70.0)
    hatches: List[Polyline] = []

    for reg_idx, reg in enumerate(layer.regions):
        angle = (base_angle + angle_offsets[reg_idx % len(angle_offsets)]) % 180.0 if settings.vary_angle_by_region else base_angle
        for poly in _region_to_inset_polygons(reg, inset_mm):
            hatches.extend(
                _hatch_polygon(
                    poly,
                    spacing_mm,
                    angle,
                    mode=mode,
                    amp_override=settings.squiggle_amp_mm,
                    freq_override=settings.squiggle_freq,
                )
            )
    return hatches
