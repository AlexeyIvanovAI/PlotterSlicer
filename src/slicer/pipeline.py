# @author Alexey Ivanov
"""Unified load, transform, hatch, and optimize pipeline for SVG and raster inputs."""

from pathlib import Path
from typing import List, Tuple

from src.core.optimizer import (
    clip_layers_to_boundary,
    compute_bounds,
    optimize_polylines,
    transform_layers_to_bed,
)
from src.core.settings import ColourLayer, PlotJob, PlotterSettings
from src.slicer.hatching import generate_layer_hatches
from src.slicer.svg_parser import parse_svg
from src.vision.raster_tracer import trace_raster_image

SVG_EXTENSIONS = {".svg"}
RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}


def load_raw_layers(file_path: str, settings: PlotterSettings) -> List[ColourLayer]:
    """Load an SVG or raster image into raw (unscaled) ColourLayers."""
    ext = Path(file_path).suffix.lower()
    if ext in SVG_EXTENSIONS:
        return parse_svg(file_path, curve_steps=settings.curve_steps)
    if ext in RASTER_EXTENSIONS:
        return trace_raster_image(file_path, settings)
    raise ValueError(f"Unsupported file format: {ext}")


def prepare_layers(
    source_path: str, raw_layers: List[ColourLayer], settings: PlotterSettings
) -> PlotJob:
    """Fast Prepare preview: scale raw layers to bed without clipping, hatching, or TSP."""
    bed_layers, bed_bounds = transform_layers_to_bed(raw_layers, settings)
    return PlotJob(source_path=source_path, layers=bed_layers, bed_bounds=bed_bounds)


def process_layers(
    source_path: str,
    raw_layers: List[ColourLayer],
    settings: PlotterSettings,
    clip_to_boundary: bool = True,
) -> PlotJob:
    """Scale raw layers to bed, clip to boundary, generate hatches, and optimize toolpaths."""
    bed_layers, _ = transform_layers_to_bed(raw_layers, settings)
    if clip_to_boundary:
        bed_layers = clip_layers_to_boundary(bed_layers, settings)

    single_layer = len(bed_layers) == 1
    for layer in bed_layers:
        layer.hatches = generate_layer_hatches(layer, settings, single_layer=single_layer)
        if settings.optimize_paths:
            layer.outlines = optimize_polylines(layer.outlines, start=settings.bed_center)
            layer.hatches  = optimize_polylines(layer.hatches, start=settings.bed_center)

    return PlotJob(
        source_path=source_path,
        layers=bed_layers,
        bed_bounds=compute_bounds(bed_layers),
    )


def slice_file(file_path: str, settings: PlotterSettings) -> Tuple[List[ColourLayer], PlotJob]:
    """Load and slice a file end-to-end, returning (raw_layers, sliced_job)."""
    raw_layers = load_raw_layers(file_path, settings)
    job = process_layers(file_path, raw_layers, settings)
    return raw_layers, job
