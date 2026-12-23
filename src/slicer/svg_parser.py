"""SVG loader using svgelements with per-segment curve flattening and colour grouping."""

from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

from svgelements import Close, Color, Line, Move, Path, Shape, SVG

from src.core.settings import ColourLayer, FilledRegion, Point2D, Polyline


def _color_to_hex(color: Optional[Color]) -> Optional[str]:
    if color is None or color.value is None:
        return None
    if color.alpha == 0:
        return None
    return f"#{color.red:02X}{color.green:02X}{color.blue:02X}"


def _sample_path(path: Path, curve_steps: int) -> List[Tuple[List[Point2D], bool]]:
    """Flatten an svgelements Path into subpaths of (points, is_closed)."""
    subpaths: List[Tuple[List[Point2D], bool]] = []
    current: List[Point2D] = []
    steps = max(1, int(curve_steps))

    for seg in path.segments():
        if isinstance(seg, Move):
            if len(current) >= 2:
                subpaths.append((current, False))
            if seg.end is not None:
                current = [(float(seg.end.x), float(seg.end.y))]
            else:
                current = []
            continue

        if isinstance(seg, (Line, Close)):
            if not current and seg.start is not None:
                current.append((float(seg.start.x), float(seg.start.y)))
            if seg.end is not None:
                pt = (float(seg.end.x), float(seg.end.y))
                if not current or pt != current[-1]:
                    current.append(pt)
            if isinstance(seg, Close) and len(current) >= 2:
                if current[0] != current[-1]:
                    current.append(current[0])
                subpaths.append((current, True))
                current = []
            continue

        # Curved segments (CubicBezier, QuadraticBezier, Arc)
        if not current and seg.start is not None:
            current.append((float(seg.start.x), float(seg.start.y)))
        for i in range(1, steps + 1):
            p = seg.point(i / float(steps))
            if p is not None:
                pt = (float(p.x), float(p.y))
                if not current or pt != current[-1]:
                    current.append(pt)

    if len(current) >= 2:
        is_closed = len(current) >= 3 and current[0] == current[-1]
        subpaths.append((current, is_closed))

    return subpaths


def parse_svg(svg_path: str, curve_steps: int = 6) -> List[ColourLayer]:
    """Parse an SVG file into ColourLayers grouped by stroke/fill hex colour."""
    svg = SVG.parse(svg_path)
    layer_map: Dict[str, ColourLayer] = OrderedDict()

    def get_layer(hex_color: str) -> ColourLayer:
        if hex_color not in layer_map:
            layer_map[hex_color] = ColourLayer(
                name=f"Pen {hex_color}",
                hex_color=hex_color,
            )
        return layer_map[hex_color]

    for elem in svg.elements():
        if not isinstance(elem, Shape):
            continue
        try:
            path = Path(elem)
            path.reify()
        except Exception:
            continue

        stroke_hex = _color_to_hex(getattr(elem, "stroke", None))
        fill_hex = _color_to_hex(getattr(elem, "fill", None))

        # SVG spec defaults to black fill if neither stroke nor fill is set.
        if stroke_hex is None and fill_hex is None:
            stroke_hex = "#000000"

        subpaths = _sample_path(path, curve_steps)
        if not subpaths:
            continue

        outline_color = stroke_hex or fill_hex
        if outline_color is not None:
            outline_layer = get_layer(outline_color)
            for pts, is_closed in subpaths:
                outline_layer.outlines.append(
                    Polyline(points=pts, is_hatch=False, is_closed=is_closed)
                )

        if fill_hex is not None:
            fill_layer = get_layer(fill_hex)
            for pts, is_closed in subpaths:
                if is_closed and len(pts) >= 4:
                    fill_layer.regions.append(FilledRegion(exterior=pts))

    return list(layer_map.values())
