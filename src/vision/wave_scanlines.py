# @author Alexey Ivanov
"""High-resolution Amplitude + Frequency Modulated Wave Scanlines with Edge-Lock."""

import math
from typing import List, Optional, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


def _rotate_maps(
    luma_f: np.ndarray, edge_f: np.ndarray, fg_f: np.ndarray, angle_deg: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Rotate luminance, Sobel edge, and foreground mask maps by -angle_deg."""
    h, w   = luma_f.shape
    cx, cy = w * 0.5, h * 0.5
    diag   = int(math.ceil(math.hypot(w, h)))
    mat    = cv2.getRotationMatrix2D((cx, cy), -float(angle_deg), 1.0)
    mat[0, 2] += (diag - w) * 0.5
    mat[1, 2] += (diag - h) * 0.5

    rot_luma = cv2.warpAffine(luma_f, mat, (diag, diag), flags=cv2.INTER_LINEAR, borderValue=1.0)
    rot_edge = cv2.warpAffine(edge_f, mat, (diag, diag), flags=cv2.INTER_LINEAR, borderValue=0.0)
    rot_fg   = cv2.warpAffine(fg_f, mat, (diag, diag), flags=cv2.INTER_NEAREST, borderValue=0.0)
    inv_mat  = cv2.invertAffineTransform(mat)
    return rot_luma, rot_edge, rot_fg, inv_mat


def _map_back(x: float, y: float, inv_mat: np.ndarray) -> Point2D:
    ox = float(inv_mat[0, 0] * x + inv_mat[0, 1] * y + inv_mat[0, 2])
    oy = float(inv_mat[1, 0] * x + inv_mat[1, 1] * y + inv_mat[1, 2])
    return ox, oy


class WaveScanlineGenerator:
    """Generates amplitude + frequency modulated scanlines with continuous phase integration."""

    def __init__(
        self,
        spacing_px: int = 8,
        amplitude_px: float = 4.6,
        edge_lock: float = 0.65,
        angle_deg: float = 0.0,
        white_cutoff: int = 238,
        tonal_gamma: float = 1.20,
    ):
        self.spacing_px   = max(3, min(24, int(spacing_px)))
        self.amplitude_px = max(0.5, min(12.0, float(amplitude_px)))
        self.edge_lock    = max(0.0, min(1.0, float(edge_lock)))
        self.angle_deg    = float(angle_deg)
        self.white_cutoff = max(150, min(255, int(white_cutoff)))
        self.tonal_gamma  = max(0.4, min(3.0, float(tonal_gamma)))

    def _trace_row(
        self,
        row_y: int,
        rot_luma: np.ndarray,
        rot_edge: np.ndarray,
        rot_fg: np.ndarray,
        inv_mat: np.ndarray,
        w_orig: int,
        h_orig: int,
        white_norm: float,
    ) -> List[Polyline]:
        diag     = rot_luma.shape[1]
        phase    = 0.0
        cur: List[Point2D]  = []
        out: List[Polyline] = []
        row_idx  = row_y // self.spacing_px
        step_x   = 1.25
        n_steps  = int(diag / step_x)
        xs       = [i * step_x for i in range(n_steps)] if row_idx % 2 == 0 else [(n_steps - 1 - i) * step_x for i in range(n_steps)]
        max_amp  = min(self.amplitude_px, 0.45 * float(self.spacing_px))
        flat_run = 0

        for x in xs:
            ix = max(0, min(diag - 1, int(round(x))))
            g  = float(rot_luma[row_y, ix])
            e  = float(rot_edge[row_y, ix])
            fg = float(rot_fg[row_y, ix]) > 0.5
            ox, oy = _map_back(float(x), float(row_y), inv_mat)
            in_bounds = (0.0 <= ox < w_orig) and (0.0 <= oy < h_orig)
            if not in_bounds or not fg or g >= white_norm:
                if len(cur) >= 2:
                    out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
                cur = []
                flat_run = 0
                continue

            dark = max(0.0, (white_norm - g) / max(white_norm, 0.05)) ** self.tonal_gamma
            freq = (0.36 + 0.72 * dark) * (1.0 + 0.45 * self.edge_lock * e)
            amp  = 0.0 if dark < 0.03 else max_amp * dark * (1.0 - 0.30 * self.edge_lock * e)
            phase += freq * step_x
            wy     = float(row_y) + amp * math.sin(phase)
            px, py = _map_back(float(x), wy, inv_mat)
            px     = max(0.0, min(float(w_orig - 1), px))
            py     = max(0.0, min(float(h_orig - 1), py))

            if amp == 0.0 and len(cur) >= 2 and flat_run > 0:
                cur[-1] = (px, py)
                continue
            flat_run = flat_run + 1 if amp == 0.0 else 0
            cur.append((px, py))

        if len(cur) >= 2:
            out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
        return out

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
        white_norm = float(self.white_cutoff) / 255.0
        fg_f       = (fg_mask > 0).astype(np.float32) if fg_mask is not None else np.ones((h, w), dtype=np.float32)
        gx         = cv2.Sobel(luma_f, cv2.CV_32F, 1, 0, ksize=3)
        gy         = cv2.Sobel(luma_f, cv2.CV_32F, 0, 1, ksize=3)
        edge_f     = np.clip(cv2.magnitude(gx, gy) * 1.6, 0.0, 1.0)

        rot_luma, rot_edge, rot_fg, inv_mat = _rotate_maps(luma_f, edge_f, fg_f, self.angle_deg)
        polylines: List[Polyline] = []
        for row_y in range(self.spacing_px // 2, rot_luma.shape[0], self.spacing_px):
            polylines.extend(
                self._trace_row(row_y, rot_luma, rot_edge, rot_fg, inv_mat, w, h, white_norm)
            )
        return polylines


def extract_wave_scanlines_layer(
    rgb: np.ndarray,
    settings: PlotterSettings,
    luma_map: Optional[np.ndarray] = None,
    fg_mask: Optional[np.ndarray] = None,
) -> ColourLayer:
    """Run Modulated Wave Scanlines pass and return a single black ColourLayer."""
    gen = WaveScanlineGenerator(
        spacing_px=settings.wave_spacing_px,
        amplitude_px=settings.wave_amplitude_px,
        edge_lock=settings.wave_edge_lock,
        angle_deg=settings.hatch_angle_deg,
        white_cutoff=settings.raster_white_threshold,
        tonal_gamma=settings.tonal_gamma,
    )
    return ColourLayer(
        name="Wave Scanlines (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb, luma_map=luma_map, fg_mask=fg_mask),
        regions=[],
    )
