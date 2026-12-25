# @author Alexey Ivanov
"""Multi-object bed plate model, per-object transforms, and plate-wide merging/slicing."""

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple

from src.core.optimizer import (
    clip_layers_to_boundary,
    compute_bounds,
    optimize_polylines,
    transform_layers_to_bed,
)
from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Point2D
from src.slicer.hatching import generate_layer_hatches


@dataclass
class BedObject:
    """Single SVG or raster object placed independently on the 2D plotter bed."""

    object_id:          int
    name:               str
    source_path:        str
    is_raster:          bool
    center_x_mm:        float                = 100.0
    center_y_mm:        float                = 100.0
    scale:              float                = 1.0
    locked:             bool                 = False
    visible:            bool                 = True
    raw_layers:         List[ColourLayer]    = field(default_factory=list)
    cbn_doc:            Optional[Any]        = None
    edited_rgb:         Optional[Any]        = None
    settings_overrides: Dict[str, Any]       = field(default_factory=dict)


def effective_settings(obj: BedObject, global_settings: PlotterSettings) -> PlotterSettings:
    """Return a PlotterSettings copy with this object's overrides and placement applied."""
    valid_keys = {k: v for k, v in obj.settings_overrides.items() if hasattr(global_settings, k)}
    valid_keys["art_center_x_mm"]    = obj.center_x_mm
    valid_keys["art_center_y_mm"]    = obj.center_y_mm
    valid_keys["art_scale_override"] = obj.scale
    return replace(global_settings, **valid_keys)


def init_object_placement(obj: BedObject, global_settings: PlotterSettings) -> None:
    """Fit and center a BedObject inside the current printable boundary box."""
    bcx, bcy         = global_settings.boundary_center()
    _bx, _by, bw, bh = global_settings.boundary_rect()
    eff              = effective_settings(obj, global_settings)

    if obj.cbn_doc is not None:
        avail_h         = bh - (14.0 if eff.cbn_include_legend else 0.0)
        obj.scale       = min(bw / max(obj.cbn_doc.width, 1.0), max(20.0, avail_h) / max(obj.cbn_doc.height, 1.0))
        obj.center_x_mm = bcx
        obj.center_y_mm = bcy + (7.0 if eff.cbn_include_legend else 0.0)
        return

    bounds = compute_bounds(obj.raw_layers)
    if bounds is None:
        obj.scale       = 1.0
        obj.center_x_mm = bcx
        obj.center_y_mm = bcy
        return
    src_w           = max(bounds[2] - bounds[0], 1e-6)
    src_h           = max(bounds[3] - bounds[1], 1e-6)
    obj.scale       = min(bw / src_w, bh / src_h)
    obj.center_x_mm = bcx
    obj.center_y_mm = bcy


def _sync_layer_outlines(layers: List[ColourLayer], slice_mode: bool) -> None:
    """Apply per-layer draw_outlines on slice; show region borders in Prepare so colours are visible."""
    from src.core.settings import Polyline
    for lyr in layers:
        if not lyr.regions:
            continue
        if slice_mode and not lyr.draw_outlines:
            lyr.outlines = []
        elif (lyr.draw_outlines or not slice_mode) and not lyr.outlines:
            lyr.outlines = [Polyline(points=r.exterior, is_closed=True) for r in lyr.regions if len(r.exterior) >= 3]


def _build_single_object(
    obj: BedObject, global_settings: PlotterSettings, slice_mode: bool
) -> Tuple[List[ColourLayer], Optional[Tuple[float, float, float, float]], List[Tuple[int, int, List[Point2D], List[List[Point2D]]]]]:
    eff = effective_settings(obj, global_settings)

    if obj.cbn_doc is not None:
        from src.vision.colour_by_number import build_cbn_job
        job, hits = build_cbn_job(obj.cbn_doc, eff, slice_mode=slice_mode)
        tagged    = [(obj.object_id, rid, ext, holes) for rid, ext, holes in hits]
        return job.layers, job.bed_bounds, tagged

    bed_layers, bed_bounds = transform_layers_to_bed(obj.raw_layers, eff)
    _sync_layer_outlines(bed_layers, slice_mode=slice_mode)
    if not slice_mode:
        return bed_layers, bed_bounds, []

    bed_layers   = clip_layers_to_boundary(bed_layers, eff)
    single_layer = len(bed_layers) == 1
    for lyr in bed_layers:
        lyr.hatches = generate_layer_hatches(lyr, eff, single_layer=single_layer)
    return bed_layers, compute_bounds(bed_layers), []


def _is_ink_layer(name: str) -> bool:
    low = name.lower()
    return "line art" in low or "ink" in low or "shadow" in low


def _merge_plate_layers(
    layers: List[ColourLayer], settings: PlotterSettings, slice_mode: bool
) -> List[ColourLayer]:
    grouped: "OrderedDict[Tuple[str, str], ColourLayer]" = OrderedDict()
    for lyr in layers:
        if not lyr.enabled: continue
        key = (lyr.name, lyr.hex_color.upper())
        if key not in grouped:
            grouped[key] = ColourLayer(
                name=lyr.name,
                hex_color=lyr.hex_color,
                enabled=True,
                shading_enabled=lyr.shading_enabled,
                spacing_scale=lyr.spacing_scale,
                shading_mode=lyr.shading_mode,
                spacing_mm=lyr.spacing_mm,
                angle_deg=lyr.angle_deg,
                draw_outlines=lyr.draw_outlines,
            )
        dst = grouped[key]
        dst.outlines.extend(lyr.outlines)
        dst.regions.extend(lyr.regions)
        dst.hatches.extend(lyr.hatches)

    # Keep black ink/shadow layers last so they plot cleanly on top of colour fills.
    normal = [l for l in grouped.values() if not _is_ink_layer(l.name)]
    inks   = [l for l in grouped.values() if _is_ink_layer(l.name)]
    merged = normal + inks

    if slice_mode and settings.optimize_paths:
        for lyr in merged:
            lyr.outlines = optimize_polylines(lyr.outlines, start=settings.bed_center)
            lyr.hatches  = optimize_polylines(lyr.hatches, start=settings.bed_center)
    return merged


def build_plate_job(
    objects: List[BedObject], global_settings: PlotterSettings, slice_mode: bool = False
) -> Tuple[PlotJob, Dict[int, Tuple[float, float, float, float]], List[Tuple[int, int, List[Point2D], List[List[Point2D]]]]]:
    """Build a combined PlotJob across all visible BedObjects, plus per-object bounds and CBN hits."""
    all_layers: List[ColourLayer] = []
    obj_bounds: Dict[int, Tuple[float, float, float, float]] = {}
    all_hits:   List[Tuple[int, int, List[Point2D], List[List[Point2D]]]] = []
    names:      List[str] = []

    for obj in objects:
        if not obj.visible: continue
        names.append(obj.name)
        lyrs, bnd, hits = _build_single_object(obj, global_settings, slice_mode=slice_mode)
        all_layers.extend(lyrs)
        if bnd is not None:
            obj_bounds[obj.object_id] = bnd
        all_hits.extend(hits)

    merged = _merge_plate_layers(all_layers, global_settings, slice_mode=slice_mode)
    label  = names[0] if len(names) == 1 else f"Plate ({len(names)} objects)"
    job    = PlotJob(source_path=label, layers=merged, bed_bounds=compute_bounds(merged))
    return job, obj_bounds, all_hits
