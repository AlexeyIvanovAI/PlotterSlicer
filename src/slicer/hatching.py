# @author Alexey Ivanov
"""Polygon shading and hatching engine powered by PatternRegistry strategies."""

from typing import List, Tuple

from shapely.geometry import Polygon

from src.core.settings import (
    SHADING_CROSS,
    SHADING_STANDARD,
    ColourLayer,
    FilledRegion,
    PlotterSettings,
    Polyline,
)
from src.slicer.patterns import DEFAULT_PATTERN_REGISTRY


def _hatch_polygon(
    poly: Polygon,
    spacing_mm: float,
    angle_deg: float,
    mode: str = SHADING_STANDARD,
    amp_override: float = 0.0,
    freq_override: float = 0.0,
) -> List[Polyline]:
    if poly.is_empty or poly.area < 0.25: return []
    cfg = PlotterSettings(squiggle_amp_mm=amp_override, squiggle_freq=freq_override)
    return DEFAULT_PATTERN_REGISTRY.get(mode).generate(poly, max(0.2, float(spacing_mm)), angle_deg, cfg)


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
        ok, spacing_mm = compute_physical_spacing(
            layer.effective_luminance(), settings, mode, spacing_scale=layer.spacing_scale
        )
        if not ok:
            return False, mode, spacing_mm
    else:
        if layer.spacing_mm is not None and layer.spacing_mm > 0.0:
            base = float(layer.spacing_mm)
        else:
            base = float(settings.hatch_spacing_mm) * max(0.3, float(layer.spacing_scale))
        density    = max(0.30, min(3.00, float(settings.shading_density_scale)))
        spacing_mm = max(0.25, base / density)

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

    pattern       = DEFAULT_PATTERN_REGISTRY.get(mode)
    inset_mm      = max(0.0, float(settings.shading_inset_mm))
    base_angle    = float(layer.angle_deg) if layer.angle_deg is not None else float(settings.hatch_angle_deg)
    angle_offsets = (0.0, 35.0, -35.0, 70.0)
    hatches: List[Polyline] = []

    for reg_idx, reg in enumerate(layer.regions):
        angle = (base_angle + angle_offsets[reg_idx % len(angle_offsets)]) % 180.0 if settings.vary_angle_by_region else base_angle
        for poly in _region_to_inset_polygons(reg, inset_mm):
            if poly.is_empty or poly.area < 0.25: continue
            hatches.extend(pattern.generate(poly, spacing_mm, angle, settings))
    return hatches
