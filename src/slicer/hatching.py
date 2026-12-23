"""Polygon shading and hatching engine using shapely."""

from typing import List

from shapely import affinity
from shapely.geometry import GeometryCollection, LineString, MultiLineString, Polygon

from src.core.settings import ColourLayer, FilledRegion, PlotterSettings, Polyline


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


def _hatch_polygon(poly: Polygon, spacing_mm: float, angle_deg: float) -> List[Polyline]:
    if poly.is_empty or poly.area < 0.25:
        return []
    spacing = max(0.2, float(spacing_mm))

    # Rotate polygon so scanlines are purely horizontal, then rotate results back.
    rotated = affinity.rotate(poly, -angle_deg, origin=(0.0, 0.0))
    min_x, min_y, max_x, max_y = rotated.bounds
    if max_y - min_y < spacing * 0.5:
        return []

    hatches: List[Polyline] = []
    y = min_y + spacing * 0.5
    reverse = False
    while y < max_y:
        scan = LineString([(min_x - 1.0, y), (max_x + 1.0, y)])
        clipped = rotated.intersection(scan)
        segs = _extract_linestrings(clipped)
        if reverse:
            segs.reverse()
        for seg in segs:
            back = affinity.rotate(seg, angle_deg, origin=(0.0, 0.0))
            pts = [(float(x), float(yy)) for x, yy in back.coords]
            if reverse:
                pts.reverse()
            if len(pts) >= 2:
                hatches.append(Polyline(points=pts, is_hatch=True, is_closed=False))
        reverse = not reverse
        y += spacing

    return hatches


def _region_to_polygon(region: FilledRegion) -> Polygon:
    holes = [h for h in region.holes if len(h) >= 3]
    poly = Polygon(region.exterior, holes)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly


def generate_layer_hatches(
    layer: ColourLayer, settings: PlotterSettings, single_layer: bool = False
) -> List[Polyline]:
    """Generate clipped hatch polylines for all filled regions in a ColourLayer."""
    if not settings.hatch_enabled or not layer.regions:
        return []

    do_cross = settings.cross_hatch and (
        single_layer or layer.luminance() <= settings.cross_hatch_dark_threshold
    )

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
                _hatch_polygon(poly, settings.hatch_spacing_mm, settings.hatch_angle_deg)
            )
            if do_cross:
                hatches.extend(
                    _hatch_polygon(
                        poly, settings.hatch_spacing_mm, settings.hatch_angle_deg + 90.0
                    )
                )
    return hatches
