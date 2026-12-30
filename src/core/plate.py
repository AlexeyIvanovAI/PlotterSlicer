# @author Alexey Ivanov
"""Multi-object bed plate model, Auto B&W single-pen mode, UI-only region numbers, and plate slicing."""

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple

from src.core.history import HistoryStack
from src.core.optimizer import (
    clip_layers_to_boundary,
    compute_bounds,
    optimize_polylines,
    transform_layers_to_bed,
)
from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Point2D, Polyline
from src.slicer.hatching import generate_layer_hatches
from src.vision.stick_font import render_number_strokes

RegionHit = Tuple[int, int, int, List[Point2D], List[List[Point2D]]]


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
    auto_bw:            bool                 = False
    plot_numbers:       bool                 = False
    raw_layers:         List[ColourLayer]    = field(default_factory=list)
    cbn_doc:            Optional[Any]        = None
    edited_rgb:         Optional[Any]        = None
    preview_rgb:        Optional[Any]        = None
    preview_size:       Optional[Tuple[int, int]] = None
    trace_dirty:        bool                 = False
    settings_overrides: Dict[str, Any]       = field(default_factory=dict)
    history:            HistoryStack         = field(default_factory=HistoryStack)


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
    if bounds is None and obj.preview_size is not None:
        pw, ph = obj.preview_size
        bounds = (0.0, 0.0, float(max(1, pw)), float(max(1, ph)))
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
    for lyr in layers:
        if not lyr.regions: continue
        if slice_mode and not lyr.draw_outlines:
            lyr.outlines = []
        elif (lyr.draw_outlines or not slice_mode) and not lyr.outlines:
            lyr.outlines = [Polyline(points=r.exterior, is_closed=True) for r in lyr.regions if len(r.exterior) >= 3]


def _add_region_label(
    reg, color_num: int, slice_mode: bool, plot_numbers: bool,
    ui_annots: List[Tuple[float, float, str]], digit_strokes: List[Polyline],
) -> None:
    if reg.center is None or reg.radius < 1.6:
        return
    if not slice_mode:
        ui_annots.append((reg.center[0], reg.center[1], str(color_num)))
        return
    if plot_numbers:
        dh = max(2.2, min(6.0, reg.radius * 0.85))
        digit_strokes.extend(render_number_strokes(color_num, reg.center[0], reg.center[1], dh))


def _collect_region_meta(
    obj_id: int, bed_layers: List[ColourLayer], slice_mode: bool, plot_numbers: bool
) -> Tuple[List[RegionHit], List[Tuple[float, float, str]], Optional[ColourLayer]]:
    """Build right-click hit polygons, UI-only Prepare labels, and optional plotted stick-font numbers."""
    hits:          List[RegionHit]                = []
    ui_annots:     List[Tuple[float, float, str]] = []
    digit_strokes: List[Polyline]                 = []
    color_num = 0

    for lyr_idx, lyr in enumerate(bed_layers):
        if not lyr.regions: continue
        color_num += 1
        if not lyr.enabled: continue
        for reg in lyr.regions:
            hits.append((obj_id, lyr_idx, reg.region_id, reg.exterior, reg.holes))
            _add_region_label(reg, color_num, slice_mode, plot_numbers, ui_annots, digit_strokes)

    num_layer = (
        ColourLayer(name="Region Numbers (1-X)", hex_color="#2D5A9E", shading_enabled=False, outlines=digit_strokes)
        if digit_strokes else None
    )
    return hits, ui_annots, num_layer


def _apply_auto_bw(layers: List[ColourLayer], slice_mode: bool) -> None:
    for lyr in layers:
        if not lyr.enabled: continue
        lyr.hex_color = "#111111"


def _build_single_object(
    obj: BedObject, global_settings: PlotterSettings, slice_mode: bool
) -> Tuple[List[ColourLayer], Optional[Tuple[float, float, float, float]], List[RegionHit], List[Tuple[float, float, str]]]:
    eff          = effective_settings(obj, global_settings)
    use_bw       = obj.auto_bw or eff.auto_bw_mode
    plot_numbers = obj.plot_numbers or eff.plot_region_numbers

    bed_layers, bed_bounds = transform_layers_to_bed(obj.raw_layers, eff)
    if bed_bounds is None and not slice_mode and obj.preview_size is not None:
        pw, ph = obj.preview_size
        hw, hh = (pw * obj.scale) * 0.5, (ph * obj.scale) * 0.5
        bed_bounds = (obj.center_x_mm - hw, obj.center_y_mm - hh, obj.center_x_mm + hw, obj.center_y_mm + hh)
    _sync_layer_outlines(bed_layers, slice_mode=slice_mode)
    hits, ui_annots, num_layer = _collect_region_meta(obj.object_id, bed_layers, slice_mode, plot_numbers)

    if not slice_mode:
        if use_bw: _apply_auto_bw(bed_layers, slice_mode=False)
        return bed_layers, bed_bounds, hits, ui_annots

    bed_layers   = clip_layers_to_boundary(bed_layers, eff)
    single_layer = len(bed_layers) == 1
    for lyr in bed_layers:
        lyr.hatches = generate_layer_hatches(lyr, eff, single_layer=single_layer)
    if use_bw:
        _apply_auto_bw(bed_layers, slice_mode=True)
    if num_layer is not None:
        bed_layers.extend(clip_layers_to_boundary([num_layer], eff))
    return bed_layers, compute_bounds(bed_layers), hits, []


def _merge_plate_layers(
    layers: List[ColourLayer], settings: PlotterSettings, slice_mode: bool
) -> List[ColourLayer]:
    # Preserve exact layer boundaries and visible Colour Layers order (never mix across layers).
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
                mean_luminance=lyr.mean_luminance,
            )
        dst = grouped[key]
        dst.outlines.extend(lyr.outlines)
        dst.regions.extend(lyr.regions)
        dst.hatches.extend(lyr.hatches)

    merged = list(grouped.values())
    if slice_mode and settings.optimize_paths:
        for lyr in merged:
            lyr.outlines = optimize_polylines(lyr.outlines, start=settings.bed_center)
            lyr.hatches  = optimize_polylines(lyr.hatches, start=settings.bed_center)
    return merged


def build_plate_job(
    objects: List[BedObject], global_settings: PlotterSettings, slice_mode: bool = False
) -> Tuple[PlotJob, Dict[int, Tuple[float, float, float, float]], List[RegionHit]]:
    """Build combined PlotJob across visible BedObjects, plus per-object bounds and region hits."""
    all_layers: List[ColourLayer]                          = []
    obj_bounds: Dict[int, Tuple[float, float, float, float]] = {}
    all_hits:   List[RegionHit]                            = []
    all_annots: List[Tuple[float, float, str]]             = []
    names:      List[str]                                  = []

    for obj in objects:
        if not obj.visible: continue
        names.append(obj.name)
        lyrs, bnd, hits, annots = _build_single_object(obj, global_settings, slice_mode=slice_mode)
        all_layers.extend(lyrs)
        if bnd is not None:
            obj_bounds[obj.object_id] = bnd
        all_hits.extend(hits)
        all_annots.extend(annots)

    merged = _merge_plate_layers(all_layers, global_settings, slice_mode=slice_mode)
    label  = names[0] if len(names) == 1 else f"Plate ({len(names)} objects)"
    job    = PlotJob(source_path=label, layers=merged, bed_bounds=compute_bounds(merged), annotations=all_annots)
    return job, obj_bounds, all_hits
