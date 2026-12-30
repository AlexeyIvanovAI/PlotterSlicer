# @author Alexey Ivanov
"""Plotter G-code generator delegating to modular GCodeDialect profiles."""

from typing import List

from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Polyline
from src.slicer.gcode_dialects import (
    DEFAULT_DIALECT_REGISTRY,
    MARKER_INITIAL_Z,
    MARKER_PEN_SWAP,
    GCodeDialect,
)


def _emit_polyline(
    lines: List[str], poly: Polyline, settings: PlotterSettings, dialect: GCodeDialect
) -> None:
    if len(poly.points) < 2:
        return
    feed_draw = poly.feed_override if poly.feed_override is not None else settings.feed_draw
    x0, y0    = poly.points[0]
    lines.extend(dialect.pen_up(settings))
    lines.append(dialect.move_travel(x0, y0, settings))
    lines.extend(dialect.pen_down(settings, z_override=poly.z_override))
    for x, y in poly.points[1:]:
        lines.append(dialect.move_draw(x, y, feed_draw, settings))


def _emit_skirt(
    lines: List[str], settings: PlotterSettings, dialect: GCodeDialect
) -> None:
    bx, by, bw, bh = settings.boundary_rect()
    x0, y0         = bx, by
    x1, y1         = bx + bw, by + bh
    skirt_poly     = Polyline(
        points=[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)],
        is_closed=True,
    )
    lines.append("; --- Skirt boundary ---")
    _emit_polyline(lines, skirt_poly, settings, dialect)
    lines.extend(dialect.pen_up(settings))


def _group_layers_by_pen(
    enabled_layers: List[ColourLayer], settings: PlotterSettings
) -> List[List[ColourLayer]]:
    """Group enabled layers into distinct pen passes (1 group in Auto B&W or single-colour mode)."""
    if not enabled_layers:
        return []
    if settings.auto_bw_mode:
        return [list(enabled_layers)]

    groups: List[List[ColourLayer]] = []
    color_index: dict[str, int] = {}
    for layer in enabled_layers:
        norm_hex = (layer.hex_color or "#111111").strip().upper()
        if norm_hex not in color_index:
            color_index[norm_hex] = len(groups)
            groups.append([])
        groups[color_index[norm_hex]].append(layer)
    return groups


def generate_gcode(
    job: PlotJob, settings: PlotterSettings, include_skirt: bool = True
) -> List[str]:
    """Compile a PlotJob into G-code lines using the active GCodeDialect profile."""
    dialect        = DEFAULT_DIALECT_REGISTRY.get(settings.gcode_dialect)
    enabled_layers: List[ColourLayer] = [
        layer for layer in job.layers if layer.enabled and layer.all_polylines()
    ]
    lines = dialect.header(job, settings)

    if not enabled_layers:
        lines.append("; No enabled paths to plot")
        return lines

    if include_skirt and settings.enable_skirt:
        _emit_skirt(lines, settings, dialect)

    pen_groups = _group_layers_by_pen(enabled_layers, settings)
    for group_idx, group in enumerate(pen_groups):
        if group_idx > 0:
            rep = group[0]
            lines.extend(dialect.pen_swap(rep.hex_color, rep.name, settings))
        for layer in group:
            lines.append(f"; LAYER: {layer.name} ({layer.hex_color})")
            for poly in layer.all_polylines():
                _emit_polyline(lines, poly, settings, dialect)

    if len(pen_groups) <= 1:
        assert not any(ln.startswith(MARKER_PEN_SWAP) for ln in lines)

    lines.extend(dialect.footer(settings))
    return lines
