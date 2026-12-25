# @author Alexey Ivanov
"""Two-pass PNG/JPEG raster-to-vector tracer (Dedicated Line Art + Cel-Shaded Colour)."""

from typing import Callable, List, Optional

import numpy as np
from PIL import Image

from src.core.settings import (
    VECTORIZE_COLOR_ONLY,
    VECTORIZE_LINE_AND_COLOR,
    VECTORIZE_LINE_ONLY,
    ColourLayer,
    PlotterSettings,
)
from src.vision.cel_color import extract_cel_color_layers
from src.vision.line_art import extract_line_art
from src.vision.potrace_vectorizer import (
    extract_potrace_line_art_and_mask,
    is_potrace_available,
)

MAX_TRACE_DIM = 900


def _load_rgb_array(image_path: str) -> np.ndarray:
    """Load an image via Pillow, flatten alpha onto white, and resize if very large."""
    img = Image.open(image_path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img).convert("RGB")
    else:
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > MAX_TRACE_DIM:
        scale = MAX_TRACE_DIM / float(max(w, h))
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    return np.array(img, dtype=np.uint8)


def _emit(cb: Optional[Callable[[int, str], None]], pct: int, msg: str) -> None:
    if cb is not None:
        cb(pct, msg)


def trace_raster_image(
    image_path: str,
    settings: PlotterSettings,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> List[ColourLayer]:
    """Run two-pass vectorization based on settings.vectorize_mode."""
    _emit(progress_cb, 10, "Tracing: Loading image (10%)")
    rgb        = _load_rgb_array(image_path)
    mode       = settings.vectorize_mode
    layers: List[ColourLayer]         = []
    line_layer: Optional[ColourLayer] = None
    ink_mask: Optional[np.ndarray]    = None

    if mode in (VECTORIZE_LINE_AND_COLOR, VECTORIZE_LINE_ONLY):
        _emit(progress_cb, 35, "Tracing: Neural Ink (35%)")
        if is_potrace_available():
            line_layer, ink_mask = extract_potrace_line_art_and_mask(rgb, settings)
        else:
            line_layer = extract_line_art(rgb, settings)

    if mode in (VECTORIZE_LINE_AND_COLOR, VECTORIZE_COLOR_ONLY):
        _emit(progress_cb, 70, "Tracing: Colour Regions (70%)")
        keep_outlines = mode == VECTORIZE_COLOR_ONLY
        layers.extend(
            extract_cel_color_layers(rgb, settings, keep_outlines=keep_outlines, ink_mask=ink_mask)
        )

    if line_layer is not None and line_layer.outlines:
        layers.append(line_layer)

    _emit(progress_cb, 100, "Done (100%)")
    return layers
