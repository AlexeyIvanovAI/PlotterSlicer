# @author Alexey Ivanov
"""Potrace CLI wrapper with Scharr sharpness gating and auto-scaled speckle cleanup."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional

import cv2
import numpy as np
from PIL import Image

from src.core.paths import resource_path
from src.core.settings import (
    PREPROCESS_BRIGHTNESS,
    PREPROCESS_NEURAL,
    ColourLayer,
    PlotterSettings,
    Polyline,
)
from src.slicer.svg_parser import parse_svg
from src.vision.neural_line_art import extract_neural_ink_gray


def find_potrace_binary() -> Optional[str]:
    """Locate bundled bin/potrace(.exe) first, then fall back to PATH."""
    exe_name = "potrace.exe" if sys.platform.startswith("win") else "potrace"
    bundled  = resource_path(f"bin/{exe_name}")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("potrace")


def potrace_subprocess_kwargs() -> Dict[str, object]:
    """Return subprocess kwargs that suppress console windows on Windows."""
    kwargs: Dict[str, object] = {"check": True, "capture_output": True, "text": True}
    if sys.platform.startswith("win") and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs


def is_potrace_available() -> bool:
    return find_potrace_binary() is not None


def _scharr_edge_gate(gray: np.ndarray, sens: int, tc: int) -> np.ndarray:
    """Return mask of regions with crisp local gradient (drops blurry/soft background grime)."""
    gx       = cv2.Scharr(gray, cv2.CV_32F, 1, 0)
    gy       = cv2.Scharr(gray, cv2.CV_32F, 0, 1)
    grad     = cv2.magnitude(gx, gy)
    grad_dil = cv2.dilate(grad, np.ones((3, 3), np.uint8))
    thr      = max(35.0, 120.0 - sens * 4.5 + tc * 5.5)
    return (grad_dil >= thr).astype(np.uint8) * 255


def _build_opencv_ink(rgb: np.ndarray, settings: PlotterSettings, scale: float) -> np.ndarray:
    h, w  = rgb.shape[:2]
    work  = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC) if scale > 1.0 else rgb
    tc    = max(0, min(10, int(settings.line_art_texture_cleanup)))
    if tc > 0:
        work = cv2.edgePreservingFilter(
            work, flags=cv2.RECURS_FILTER, sigma_s=float(15 + tc * 6), sigma_r=0.08 + tc * 0.025
        )
    gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
    sens = max(1, min(15, int(settings.line_art_sensitivity)))

    if settings.potrace_preprocess == PREPROCESS_BRIGHTNESS:
        blurred = cv2.GaussianBlur(gray, (3, 3), 0.8)
        cutoff  = max(40, min(230, 95 + sens * 8))
        return (blurred < cutoff).astype(np.uint8) * 255

    filtered = cv2.bilateralFilter(gray, d=5, sigmaColor=20, sigmaSpace=20)
    blur_bg  = cv2.GaussianBlur(filtered, (0, 0), 7.0 * scale)
    dodge    = cv2.divide(filtered, blur_bg, scale=255)
    dodge_th = min(248, 224 + int(sens * 1.5))
    dark_ink = (dodge < dodge_th).astype(np.uint8) * 255

    # Require a minimum local brightness drop so faint concrete stains do not trigger dodge.
    contrast_min = max(4.0, 16.0 - sens * 0.7 + tc * 1.0)
    local_drop   = (blur_bg.astype(np.int16) - filtered.astype(np.int16)) >= contrast_min
    gate         = cv2.bitwise_and(_scharr_edge_gate(filtered, sens, tc), local_drop.astype(np.uint8) * 255)
    return cv2.bitwise_and(dark_ink, gate)


def _build_bw_bitmap(rgb: np.ndarray, settings: PlotterSettings) -> tuple[np.ndarray, float]:
    """Return (binary_255_ink_on_0_bg, upscale_factor) for Potrace."""
    h, w    = rgb.shape[:2]
    scale   = 2.0 if max(h, w) < 1400 else 1.0
    raw_ink = None

    if settings.potrace_preprocess == PREPROCESS_NEURAL:
        neural_gray = extract_neural_ink_gray(rgb)
        if neural_gray is not None:
            if scale > 1.0:
                neural_gray = cv2.resize(neural_gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
            sens    = max(1, min(15, int(settings.line_art_sensitivity)))
            cutoff  = max(120, min(245, 175 + sens * 4))
            raw_ink = (neural_gray < cutoff).astype(np.uint8) * 255

    if raw_ink is None:
        raw_ink = _build_opencv_ink(rgb, settings, scale)

    # In photo / B&W mode, keep feature lines from scribbling over pure white fur (lum > 0.80).
    if settings.pass_photo_engraving or settings.auto_bw_mode:
        raw_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        if scale > 1.0:
            raw_gray = cv2.resize(raw_gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
        raw_ink[raw_gray > 204] = 0

    if settings.bright_line_suppression > 0.0:
        from src.vision.luminance import suppress_bright_lines
        raw_ink = suppress_bright_lines(raw_ink, rgb, settings.bright_line_suppression)

    # Kill 1-2px dirt dots before Potrace runs.
    k2      = np.ones((2, 2), np.uint8)
    cleaned = cv2.morphologyEx(raw_ink, cv2.MORPH_OPEN, k2)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, k2)
    return cleaned, scale


def _rescale_polylines(polylines: List[Polyline], inv_scale: float) -> List[Polyline]:
    # Potrace writes 72-DPI pt (parsed at 96 DPI by svgelements -> 4/3x), already Y-down.
    pt_to_px = 0.75 * inv_scale
    return [
        Polyline(
            points=[(x * pt_to_px, y * pt_to_px) for x, y in p.points],
            is_hatch=p.is_hatch,
            is_closed=p.is_closed,
        )
        for p in polylines
        if len(p.points) >= 2
    ]


def extract_potrace_line_art_and_mask(
    rgb: np.ndarray, settings: PlotterSettings
) -> tuple[ColourLayer, np.ndarray]:
    """Vectorize B&W ink bitmap via potrace -s and return (ColourLayer, ink_mask_at_rgb_res)."""
    potrace_bin = find_potrace_binary()
    if not potrace_bin:
        raise RuntimeError(
            "potrace CLI is not installed. Install potrace or use OpenCV line-art fallback."
        )

    ink_mask, scale = _build_bw_bitmap(rgb, settings)
    bw_img          = Image.fromarray(255 - ink_mask, mode="L").convert("1")

    area_scale = (ink_mask.shape[0] * ink_mask.shape[1]) / (1280.0 * 1850.0)
    turdsize   = max(0, int(round(settings.potrace_turdsize * max(0.5, area_scale))))
    alphamax   = max(0.0, min(1.34, float(settings.potrace_alphamax)))
    opttol     = max(0.0, float(settings.potrace_opttolerance))

    with tempfile.TemporaryDirectory() as tmp:
        bmp_path = Path(tmp) / "input.bmp"
        svg_path = Path(tmp) / "output.svg"
        bw_img.save(bmp_path, format="BMP")

        cmd = [
            potrace_bin,
            "-s",
            "-t", str(turdsize),
            "-a", f"{alphamax:.2f}",
            "-O", f"{opttol:.2f}",
            "-o", str(svg_path),
            str(bmp_path),
        ]
        subprocess.run(cmd, **potrace_subprocess_kwargs())
        svg_layers = parse_svg(str(svg_path), curve_steps=settings.curve_steps)

    outlines: List[Polyline] = []
    inv_scale = 1.0 / scale
    for lyr in svg_layers:
        outlines.extend(_rescale_polylines(lyr.outlines, inv_scale))

    h, w    = rgb.shape[:2]
    mask_1x = cv2.resize(ink_mask, (w, h), interpolation=cv2.INTER_AREA) if ink_mask.shape != (h, w) else ink_mask
    mask_1x = (mask_1x > 64).astype(np.uint8) * 255

    layer = ColourLayer(
        name="Line Art (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        mean_luminance=0.08,
        outlines=outlines,
        regions=[],
    )
    return layer, mask_1x


def extract_potrace_line_art(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Vectorize B&W ink bitmap via potrace -s and sample smooth Bezier curves."""
    layer, _ = extract_potrace_line_art_and_mask(rgb, settings)
    return layer
