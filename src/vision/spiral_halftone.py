# @author Alexey Ivanov
"""Original Archimedean Spiral Halftone pass with Dual-Frequency Ripple and Luminance Lift."""

import math
from typing import List

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


class SpiralHalftoneGenerator:
    """Generates a continuous modulated Archimedean spiral with white-area pen lifts."""

    def __init__(
        self,
        spacing_px: float = 6.0,
        amplitude_px: float = 2.8,
        white_cutoff: int = 235,
    ):
        self.spacing_px   = max(2.5, min(18.0, float(spacing_px)))
        self.amplitude_px = max(0.5, min(8.0, float(amplitude_px)))
        self.white_cutoff = max(150, min(255, int(white_cutoff)))

    def generate(self, rgb: np.ndarray) -> List[Polyline]:
        gray       = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray_f     = cv2.GaussianBlur(gray.astype(np.float32) / 255.0, (0, 0), 1.0)
        h, w       = gray.shape
        cx, cy     = w * 0.5, h * 0.5
        max_r      = math.hypot(cx, cy)
        b_rate     = self.spacing_px / (2.0 * math.pi)
        white_norm = float(self.white_cutoff) / 255.0

        r          = 1.5
        theta      = 0.0
        phase      = 0.0
        cur: List[Point2D]  = []
        out: List[Polyline] = []

        while r <= max_r:
            step_arc = 2.0
            d_theta  = step_arc / max(r, 4.0)
            theta   += d_theta
            r        = b_rate * theta
            ux, uy   = math.cos(theta), math.sin(theta)
            bx, by   = cx + r * ux, cy + r * uy
            ix, iy   = int(round(bx)), int(round(by))

            if ix < 0 or ix >= w or iy < 0 or iy >= h or float(gray_f[iy, ix]) >= white_norm:
                if len(cur) >= 2:
                    out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
                cur = []
                continue

            dark   = max(0.0, 1.0 - float(gray_f[iy, ix]))
            freq   = 0.28 + 0.55 * dark
            phase += freq * step_arc
            # Dual-frequency ripple adds crisp secondary texture in deep shadows.
            ripple = math.sin(phase) + 0.22 * dark * math.sin(2.5 * phase)
            r_mod  = max(0.5, r + self.amplitude_px * dark * ripple)
            px     = max(0.0, min(float(w - 1), cx + r_mod * ux))
            py     = max(0.0, min(float(h - 1), cy + r_mod * uy))
            cur.append((px, py))

        if len(cur) >= 2:
            out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
        return out


def extract_spiral_halftone_layer(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Run Spiral Halftone pass and return a single black ColourLayer."""
    gen = SpiralHalftoneGenerator(
        spacing_px=settings.spiral_spacing_px,
        amplitude_px=settings.spiral_amplitude_px,
        white_cutoff=settings.raster_white_threshold,
    )
    return ColourLayer(
        name="Spiral Halftone (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb),
        regions=[],
    )
