# @author Alexey Ivanov
"""Archimedean Spiral Halftone with foreground-normalized amplitude + frequency modulation."""

import math
from typing import List, Optional

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


class SpiralHalftoneGenerator:
    """Generates a continuous modulated Archimedean spiral with white-area pen lifts."""

    def __init__(
        self,
        spacing_px: float = 6.5,
        amplitude_px: float = 3.2,
        white_cutoff: int = 238,
        tonal_gamma: float = 1.25,
    ):
        self.spacing_px   = max(2.5, min(18.0, float(spacing_px)))
        self.amplitude_px = max(0.5, min(10.0, float(amplitude_px)))
        self.white_cutoff = max(150, min(255, int(white_cutoff)))
        self.tonal_gamma  = max(0.4, min(3.0, float(tonal_gamma)))

    def generate(
        self,
        rgb: np.ndarray,
        luma_map: Optional[np.ndarray] = None,
        fg_mask: Optional[np.ndarray] = None,
    ) -> List[Polyline]:
        if luma_map is None:
            gray   = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            luma_f = gray.astype(np.float32) / 255.0
        else:
            luma_f = luma_map.astype(np.float32)

        h, w       = luma_f.shape
        cx, cy     = w * 0.5, h * 0.5
        max_r      = math.hypot(cx, cy)
        b_rate     = self.spacing_px / (2.0 * math.pi)
        white_norm = max(0.05, float(self.white_cutoff) / 255.0)
        tone_map   = np.power(np.clip((white_norm - luma_f) / white_norm, 0.0, 1.0), self.tonal_gamma)
        safe_amp   = min(self.amplitude_px, 0.45 * self.spacing_px)

        r          = 1.5
        theta      = 0.0
        phase      = 0.0
        step_arc   = 1.25
        cur: List[Point2D]  = []
        out: List[Polyline] = []

        while r <= max_r:
            d_theta  = step_arc / max(r, 4.0)
            theta   += d_theta
            r        = b_rate * theta
            ux, uy   = math.cos(theta), math.sin(theta)
            bx, by   = cx + r * ux, cy + r * uy
            ix, iy   = int(round(bx)), int(round(by))

            in_fg = fg_mask is None or (0 <= ix < w and 0 <= iy < h and fg_mask[iy, ix] > 0)
            if ix < 0 or ix >= w or iy < 0 or iy >= h or not in_fg or float(luma_f[iy, ix]) >= white_norm:
                if len(cur) >= 2:
                    out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
                cur = []
                step_arc = 1.5
                continue

            tone     = float(tone_map[iy, ix])
            freq     = 0.36 + 0.72 * tone
            step_arc = 2.0 if tone < 0.04 else max(0.95, min(1.35, 0.55 / freq))
            phase   += freq * step_arc
            amp      = 0.0 if tone < 0.03 else safe_amp * tone
            ripple   = math.sin(phase) + 0.35 * (tone ** 1.4) * math.sin(2.0 * phase)
            r_mod    = max(0.5, r + amp * ripple)
            px       = max(0.0, min(float(w - 1), cx + r_mod * ux))
            py       = max(0.0, min(float(h - 1), cy + r_mod * uy))
            cur.append((px, py))

        if len(cur) >= 2:
            out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
        return out


def extract_spiral_halftone_layer(
    rgb: np.ndarray,
    settings: PlotterSettings,
    luma_map: Optional[np.ndarray] = None,
    fg_mask: Optional[np.ndarray] = None,
) -> ColourLayer:
    """Run Spiral Halftone pass and return a single black ColourLayer."""
    gen = SpiralHalftoneGenerator(
        spacing_px=settings.spiral_spacing_px,
        amplitude_px=settings.spiral_amplitude_px,
        white_cutoff=settings.raster_white_threshold,
        tonal_gamma=settings.tonal_gamma,
    )
    return ColourLayer(
        name="Spiral Halftone (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb, luma_map=luma_map, fg_mask=fg_mask),
        regions=[],
    )
