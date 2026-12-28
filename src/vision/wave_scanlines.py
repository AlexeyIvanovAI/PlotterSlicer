# @author Alexey Ivanov
"""Original Modulated Wave Scanlines pass with Edge-Locked Amplitude."""

import math
from typing import List, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


def _rotate_gray_and_edges(
    gray_f: np.ndarray, angle_deg: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rotate grayscale and Sobel edge maps by -angle_deg and return (rot_gray, rot_edge, inv_M)."""
    h, w   = gray_f.shape
    cx, cy = w * 0.5, h * 0.5
    diag   = int(math.ceil(math.hypot(w, h)))
    pad_x  = (diag - w) * 0.5
    pad_y  = (diag - h) * 0.5

    mat = cv2.getRotationMatrix2D((cx, cy), -float(angle_deg), 1.0)
    mat[0, 2] += pad_x
    mat[1, 2] += pad_y

    gx   = cv2.Sobel(gray_f, cv2.CV_32F, 1, 0, ksize=3)
    gy   = cv2.Sobel(gray_f, cv2.CV_32F, 0, 1, ksize=3)
    edge = np.clip(cv2.magnitude(gx, gy) * 1.6, 0.0, 1.0)

    rot_gray = cv2.warpAffine(gray_f, mat, (diag, diag), flags=cv2.INTER_LINEAR, borderValue=1.0)
    rot_edge = cv2.warpAffine(edge, mat, (diag, diag), flags=cv2.INTER_LINEAR, borderValue=0.0)
    inv_mat  = cv2.invertAffineTransform(mat)
    return rot_gray, rot_edge, inv_mat


def _map_back(x: float, y: float, inv_mat: np.ndarray) -> Point2D:
    ox = float(inv_mat[0, 0] * x + inv_mat[0, 1] * y + inv_mat[0, 2])
    oy = float(inv_mat[1, 0] * x + inv_mat[1, 1] * y + inv_mat[1, 2])
    return ox, oy


class WaveScanlineGenerator:
    """Generates parallel sine-modulated scanlines with Edge-Locked Amplitude."""

    def __init__(
        self,
        spacing_px: int = 8,
        amplitude_px: float = 3.5,
        edge_lock: float = 0.6,
        angle_deg: float = 0.0,
        white_cutoff: int = 235,
    ):
        self.spacing_px   = max(3, min(24, int(spacing_px)))
        self.amplitude_px = max(0.5, min(10.0, float(amplitude_px)))
        self.edge_lock    = max(0.0, min(1.0, float(edge_lock)))
        self.angle_deg    = float(angle_deg)
        self.white_cutoff = max(150, min(255, int(white_cutoff)))

    def _trace_row(
        self,
        row_y: int,
        rot_gray: np.ndarray,
        rot_edge: np.ndarray,
        inv_mat: np.ndarray,
        w_orig: int,
        h_orig: int,
        white_norm: float,
    ) -> List[Polyline]:
        diag     = rot_gray.shape[1]
        phase    = 0.0
        cur: List[Point2D]      = []
        out: List[Polyline]     = []
        row_idx  = row_y // self.spacing_px
        xs       = range(0, diag, 2) if row_idx % 2 == 0 else range(diag - 1, -1, -2)
        step_dir = 2.0

        for x in xs:
            g = float(rot_gray[row_y, x])
            e = float(rot_edge[row_y, x])
            ox, oy = _map_back(float(x), float(row_y), inv_mat)
            in_bounds = (0.0 <= ox < w_orig) and (0.0 <= oy < h_orig)
            if not in_bounds or g >= white_norm:
                if len(cur) >= 2:
                    out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
                cur = []
                continue

            dark   = max(0.0, 1.0 - g)
            freq   = (0.14 + 0.52 * dark) * (1.0 + 0.75 * self.edge_lock * e)
            amp    = self.amplitude_px * dark * (1.0 - 0.45 * self.edge_lock * e)
            phase += freq * step_dir
            wy     = float(row_y) + amp * math.sin(phase)
            px, py = _map_back(float(x), wy, inv_mat)
            px     = max(0.0, min(float(w_orig - 1), px))
            py     = max(0.0, min(float(h_orig - 1), py))
            cur.append((px, py))

        if len(cur) >= 2:
            out.append(Polyline(points=cur, is_hatch=False, is_closed=False))
        return out

    def generate(self, rgb: np.ndarray) -> List[Polyline]:
        gray       = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray_f     = cv2.GaussianBlur(gray.astype(np.float32) / 255.0, (0, 0), 0.8)
        h, w       = gray.shape
        white_norm = float(self.white_cutoff) / 255.0
        rot_gray, rot_edge, inv_mat = _rotate_gray_and_edges(gray_f, self.angle_deg)

        polylines: List[Polyline] = []
        for row_y in range(self.spacing_px // 2, rot_gray.shape[0], self.spacing_px):
            polylines.extend(
                self._trace_row(row_y, rot_gray, rot_edge, inv_mat, w, h, white_norm)
            )
        return polylines


def extract_wave_scanlines_layer(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Run Modulated Wave Scanlines pass and return a single black ColourLayer."""
    gen = WaveScanlineGenerator(
        spacing_px=settings.wave_spacing_px,
        amplitude_px=settings.wave_amplitude_px,
        edge_lock=settings.wave_edge_lock,
        angle_deg=settings.hatch_angle_deg,
        white_cutoff=settings.raster_white_threshold,
    )
    return ColourLayer(
        name="Wave Scanlines (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb),
        regions=[],
    )
