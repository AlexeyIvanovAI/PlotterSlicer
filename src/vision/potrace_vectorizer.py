# @author Alexey Ivanov
"""Potrace CLI wrapper for Inkscape-grade Bezier line-art vectorization."""

from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import List

import cv2
import numpy as np
from PIL import Image

from src.core.settings import (
    PREPROCESS_BRIGHTNESS,
    PREPROCESS_INK,
    ColourLayer,
    PlotterSettings,
    Polyline,
)
from src.slicer.svg_parser import parse_svg


def is_potrace_available() -> bool:
    return shutil.which("potrace") is not None


def _build_bw_bitmap(rgb: np.ndarray, settings: PlotterSettings) -> tuple[np.ndarray, float]:
    """Return (binary_255_ink_on_0_bg, upscale_factor) for Potrace."""
    h, w  = rgb.shape[:2]
    scale = 2.0 if max(h, w) < 1400 else 1.0
    work  = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC) if scale > 1.0 else rgb

    tc = max(0, min(10, int(settings.line_art_texture_cleanup)))
    if tc > 0:
        work = cv2.edgePreservingFilter(
            work, flags=cv2.RECURS_FILTER, sigma_s=float(15 + tc * 6), sigma_r=0.08 + tc * 0.025
        )

    gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
    sens = max(1, min(15, int(settings.line_art_sensitivity)))

    if settings.potrace_preprocess == PREPROCESS_BRIGHTNESS:
        # Classic Inkscape Brightness Cutoff: simple smoothed threshold.
        blurred = cv2.GaussianBlur(gray, (3, 3), 0.8)
        cutoff  = max(40, min(230, 95 + sens * 8))
        return (blurred < cutoff).astype(np.uint8) * 255, scale

    # Default Ink Extraction: soft dodge dark-line isolation drops flat colour backgrounds.
    filtered = cv2.bilateralFilter(gray, d=5, sigmaColor=20, sigmaSpace=20)
    blur_bg  = cv2.GaussianBlur(filtered, (0, 0), 7.0 * scale)
    dodge    = cv2.divide(filtered, blur_bg, scale=255)
    dodge_th = min(248, 224 + int(sens * 1.5))
    return (dodge < dodge_th).astype(np.uint8) * 255, scale


def _rescale_polylines(polylines: List[Polyline], inv_scale: float) -> List[Polyline]:
    if abs(inv_scale - 1.0) < 1e-6:
        return polylines
    return [
        Polyline(
            points=[(x * inv_scale, y * inv_scale) for x, y in p.points],
            is_hatch=p.is_hatch,
            is_closed=p.is_closed,
        )
        for p in polylines
        if len(p.points) >= 2
    ]


def extract_potrace_line_art(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Vectorize B&W ink bitmap via potrace -s and sample smooth Bezier curves."""
    if not is_potrace_available():
        raise RuntimeError(
            "potrace CLI is not installed. Install it on Ubuntu with:\n"
            "  sudo apt update && sudo apt install -y potrace"
        )

    ink_mask, scale = _build_bw_bitmap(rgb, settings)
    # Potrace traces black pixels (0) on white background (255).
    bw_img = Image.fromarray(255 - ink_mask, mode="L").convert("1")

    turdsize = max(0, int(settings.potrace_turdsize))
    alphamax = max(0.0, min(1.34, float(settings.potrace_alphamax)))
    opttol   = max(0.0, float(settings.potrace_opttolerance))

    with tempfile.TemporaryDirectory() as tmp:
        bmp_path = Path(tmp) / "input.bmp"
        svg_path = Path(tmp) / "output.svg"
        bw_img.save(bmp_path, format="BMP")

        cmd = [
            "potrace",
            "-s",
            "-t", str(turdsize),
            "-a", f"{alphamax:.2f}",
            "-O", f"{opttol:.2f}",
            "-o", str(svg_path),
            str(bmp_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

        svg_layers = parse_svg(str(svg_path), curve_steps=settings.curve_steps)

    outlines: List[Polyline] = []
    inv_scale = 1.0 / scale
    for lyr in svg_layers:
        outlines.extend(_rescale_polylines(lyr.outlines, inv_scale))

    return ColourLayer(
        name="Line Art (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        outlines=outlines,
        regions=[],
    )
