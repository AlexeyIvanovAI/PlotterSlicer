# @author Alexey Ivanov
"""SVG loader using svgelements with compound-path XOR holes and z-order masking."""

from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

from shapely.geometry import Polygon
from shapely.ops import unary_union
from svgelements import Close, Color, Line, Move, Path, Shape, SVG

from src.core.settings import ColourLayer, FilledRegion, Point2D, Polyline


def _color_to_hex(color: Optional[Color]) -> Optional[str]:
    if color is None or color.value is None or color.alpha == 0:
        return None
    return f"#{color.red:02X}{color.green:02X}{color.blue:02X}"


def _is_white_hex(hex_color: str) -> bool:
    hx = hex_color.lstrip("#")
    if len(hx) != 6: return False
    r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) >= 245.0


def _append_pt(pts: List[Point2D], pt: Point2D) -> None:
    if not pts or pt != pts[-1]:
        pts.append(pt)


def _sample_curve_seg(seg, steps: int, current: List[Point2D]) -> None:
    if not current and seg.start is not None:
        current.append((float(seg.start.x), float(seg.start.y)))
    for i in range(1, steps + 1):
        p = seg.point(i / float(steps))
        if p is not None:
            _append_pt(current, (float(p.x), float(p.y)))


def _handle_line_or_close(
    seg, current: List[Point2D], subpaths: List[Tuple[List[Point2D], bool]]
) -> List[Point2D]:
    if not current and seg.start is not None:
        current.append((float(seg.start.x), float(seg.start.y)))
    if seg.end is not None:
        _append_pt(current, (float(seg.end.x), float(seg.end.y)))
    if not isinstance(seg, Close) or len(current) < 2:
        return current
    if current[0] != current[-1]:
        current.append(current[0])
    subpaths.append((current, True))
    return []


def _sample_path(path: Path, curve_steps: int) -> List[Tuple[List[Point2D], bool]]:
    subpaths: List[Tuple[List[Point2D], bool]] = []
    current: List[Point2D] = []
    steps = max(1, int(curve_steps))

    for seg in path.segments():
        if isinstance(seg, Move):
            if len(current) >= 2:
                subpaths.append((current, False))
            current = [(float(seg.end.x), float(seg.end.y))] if seg.end is not None else []
        elif isinstance(seg, (Line, Close)):
            current = _handle_line_or_close(seg, current, subpaths)
        else:
            _sample_curve_seg(seg, steps, current)

    if len(current) >= 2:
        is_closed = len(current) >= 3 and current[0] == current[-1]
        subpaths.append((current, is_closed))
    return subpaths


def _extract_polygons(geom) -> List[Polygon]:
    if geom is None or geom.is_empty: return []
    if isinstance(geom, Polygon): return [geom] if geom.area > 1e-4 else []
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and g.area > 1e-4]


def _subpaths_to_xor_polygons(subpaths: List[Tuple[List[Point2D], bool]]) -> List[Polygon]:
    """Combine closed subpaths of a single SVG element using evenodd XOR."""
    combined = None
    for pts, is_closed in subpaths:
        if not is_closed or len(pts) < 4: continue
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        for valid_p in _extract_polygons(poly):
            combined = valid_p if combined is None else combined.symmetric_difference(valid_p)
    return _extract_polygons(combined)


def _polygon_to_region(poly: Polygon, z_index: int) -> FilledRegion:
    ext   = [(float(x), float(y)) for x, y in poly.exterior.coords]
    holes = [[(float(x), float(y)) for x, y in ring.coords] for ring in poly.interiors]
    return FilledRegion(exterior=ext, holes=holes, z_index=z_index)


def _bounds_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _subtract_upper_masks(
    filled_entries: List[Tuple[str, Polygon, int]],
    layer_map: Dict[str, ColourLayer],
) -> None:
    """Subtract higher z-index filled polygons from lower z-index polygons."""
    for idx, (fill_hex, poly, z_idx) in enumerate(filled_entries):
        if _is_white_hex(fill_hex):
            continue

        p_bounds = poly.bounds
        blockers = [
            up_poly
            for up_hex, up_poly, up_z in filled_entries[idx + 1 :]
            if up_z > z_idx and _bounds_overlap(p_bounds, up_poly.bounds)
        ]
        result = poly.difference(unary_union(blockers)) if blockers else poly
        for final_poly in _extract_polygons(result):
            layer_map[fill_hex].regions.append(_polygon_to_region(final_poly, z_idx))


def parse_svg(svg_path: str, curve_steps: int = 6) -> List[ColourLayer]:
    svg = SVG.parse(svg_path)
    layer_map: Dict[str, ColourLayer] = OrderedDict()
    filled_entries: List[Tuple[str, Polygon, int]] = []

    def get_layer(hex_color: str, shading: bool = True) -> ColourLayer:
        if hex_color not in layer_map:
            layer_map[hex_color] = ColourLayer(
                name=f"Pen {hex_color}",
                hex_color=hex_color,
                shading_enabled=shading,
            )
        return layer_map[hex_color]

    for z_idx, elem in enumerate(svg.elements()):
        if not isinstance(elem, Shape): continue
        try:
            path = Path(elem)
            path.reify()
        except Exception:
            continue

        stroke_hex = _color_to_hex(getattr(elem, "stroke", None))
        fill_hex   = _color_to_hex(getattr(elem, "fill", None))
        if stroke_hex is None and fill_hex is None:
            stroke_hex = "#000000"

        subpaths = _sample_path(path, curve_steps)
        if not subpaths: continue

        outline_color = stroke_hex or fill_hex
        if outline_color is not None and not (stroke_hex is None and _is_white_hex(outline_color)):
            outline_layer = get_layer(outline_color, shading=not _is_white_hex(outline_color))
            for pts, is_closed in subpaths:
                outline_layer.outlines.append(Polyline(points=pts, is_closed=is_closed))

        if fill_hex is not None:
            if not _is_white_hex(fill_hex):
                get_layer(fill_hex, shading=True)
            for poly in _subpaths_to_xor_polygons(subpaths):
                filled_entries.append((fill_hex, poly, z_idx))

    _subtract_upper_masks(filled_entries, layer_map)
    return list(layer_map.values())
