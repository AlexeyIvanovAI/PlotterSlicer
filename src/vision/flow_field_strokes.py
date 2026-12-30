# @author Alexey Ivanov
"""Multi-pass Edge Tangent Flow (ETF) streamline engraving with tonal dropout and shadow cross-hatch."""

import math
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


def _compute_etf_field(
    luma_f: np.ndarray, smoothness: float, n_iters: int = 3, fallback_deg: float = 45.0
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute smooth sign-invariant Edge Tangent Flow (tx, ty) via iterative angle-doubled filtering."""
    gx  = cv2.Scharr(luma_f, cv2.CV_32F, 1, 0)
    gy  = cv2.Scharr(luma_f, cv2.CV_32F, 0, 1)
    mag = cv2.magnitude(gx, gy)
    w_mag = mag / (float(mag.max()) + 1e-6)

    # Rotate gradient 90 deg to get initial tangent vector.
    norm = np.maximum(mag, 1e-6)
    tx = (-gy / norm).astype(np.float32)
    ty = (gx / norm).astype(np.float32)

    sig = max(1.0, float(smoothness))
    for _ in range(max(1, n_iters)):
        c2 = (tx * tx - ty * ty) * (0.15 + w_mag)
        s2 = (2.0 * tx * ty) * (0.15 + w_mag)
        c2_s = cv2.GaussianBlur(c2, (0, 0), sig)
        s2_s = cv2.GaussianBlur(s2, (0, 0), sig)
        theta = 0.5 * np.arctan2(s2_s, c2_s)
        tx = np.cos(theta).astype(np.float32)
        ty = np.sin(theta).astype(np.float32)

    # Gentle diagonal drift where gradient energy is near zero.
    flat = cv2.GaussianBlur(w_mag, (0, 0), sig) < 0.015
    if np.any(flat):
        h, w   = luma_f.shape
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        drift  = math.radians(fallback_deg) + 0.18 * np.sin(xx * 0.03 + yy * 0.025)
        tx[flat] = np.cos(drift[flat])
        ty[flat] = np.sin(drift[flat])

    return tx, ty


class _OccupancyGrid:
    """Spatial hash grid for Jobard-Lefer evenly-spaced streamline collision checks."""

    def __init__(self, cell_size: float):
        self.cell = max(2.0, float(cell_size))
        self.buckets: Dict[Tuple[int, int], List[Point2D]] = {}

    def _cell_of(self, x: float, y: float) -> Tuple[int, int]:
        return int(x // self.cell), int(y // self.cell)

    def is_too_close(self, x: float, y: float, min_dist: float) -> bool:
        cx, cy = self._cell_of(x, y)
        r2 = min_dist * min_dist
        offsets = ((-1, -1), (0, -1), (1, -1), (-1, 0), (0, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
        for dx, dy in offsets:
            for px, py in self.buckets.get((cx + dx, cy + dy), ()):
                if (px - x) * (px - x) + (py - y) * (py - y) < r2:
                    return True
        return False

    def add_points(self, pts: List[Point2D]) -> None:
        for px, py in pts:
            key = self._cell_of(px, py)
            self.buckets.setdefault(key, []).append((px, py))


def _sample_vec(
    tx: np.ndarray, ty: np.ndarray, x: float, y: float, ref_x: float, ref_y: float
) -> Tuple[float, float]:
    h, w = tx.shape
    ix = max(0, min(w - 1, int(round(x))))
    iy = max(0, min(h - 1, int(round(y))))
    vx = float(tx[iy, ix])
    vy = float(ty[iy, ix])
    if vx * ref_x + vy * ref_y < 0.0:
        vx, vy = -vx, -vy
    return vx, vy


def _march_etf_half(
    x0: float,
    y0: float,
    dir_sign: float,
    tx: np.ndarray,
    ty: np.ndarray,
    dark_map: np.ndarray,
    grid: _OccupancyGrid,
    max_steps: int,
    d_sep_min: float,
    d_sep_max: float,
    min_dark: float,
) -> List[Point2D]:
    """Trace one half of a smooth ETF streamline using RK2 until dark dropout or collision."""
    h, w   = dark_map.shape
    pts: List[Point2D] = []
    x, y   = x0, y0
    rx, ry = _sample_vec(tx, ty, x, y, 1.0, 0.0)
    rx, ry = rx * dir_sign, ry * dir_sign
    step_px = 1.8

    for _ in range(max_steps):
        vx1, vy1 = _sample_vec(tx, ty, x, y, rx, ry)
        mx, my   = x + 0.5 * step_px * vx1, y + 0.5 * step_px * vy1
        if mx < 0.0 or mx >= w or my < 0.0 or my >= h:
            break
        vx2, vy2 = _sample_vec(tx, ty, mx, my, vx1, vy1)
        nx, ny   = x + step_px * vx2, y + step_px * vy2
        if nx < 0.0 or nx >= w or ny < 0.0 or ny >= h:
            break

        local_d = float(dark_map[int(ny), int(nx)])
        if local_d < min_dark:
            break
        local_sep = d_sep_min + (d_sep_max - d_sep_min) * (1.0 - local_d)
        if grid.is_too_close(nx, ny, local_sep * 0.68):
            break

        pts.append((nx, ny))
        rx, ry = vx2, vy2
        x, y   = nx, ny
    return pts


def _trace_etf_pass(
    tx: np.ndarray,
    ty: np.ndarray,
    dark_map: np.ndarray,
    d_sep_min: float,
    d_sep_max: float,
    min_dark: float,
    max_half_steps: int,
) -> List[Polyline]:
    """Trace evenly-spaced ETF streamlines over dark_map above min_dark."""
    h, w = dark_map.shape
    seed_step = max(3, int(round(d_sep_min)))
    seeds: List[Tuple[int, int, float]] = []
    for y in range(seed_step // 2, h, seed_step):
        for x in range(seed_step // 2, w, seed_step):
            val = float(dark_map[y, x])
            if val >= min_dark:
                seeds.append((x, y, val))
    seeds.sort(key=lambda item: item[2], reverse=True)

    grid = _OccupancyGrid(d_sep_max)
    strokes: List[Polyline] = []
    for sx, sy, val in seeds:
        local_sep = d_sep_min + (d_sep_max - d_sep_min) * (1.0 - val)
        if grid.is_too_close(float(sx), float(sy), local_sep * 0.72):
            continue
        fwd = _march_etf_half(
            float(sx), float(sy), 1.0, tx, ty, dark_map, grid,
            max_half_steps, d_sep_min, d_sep_max, min_dark,
        )
        bwd = _march_etf_half(
            float(sx), float(sy), -1.0, tx, ty, dark_map, grid,
            max_half_steps, d_sep_min, d_sep_max, min_dark,
        )
        bwd.reverse()
        pts = bwd + [(float(sx), float(sy))] + fwd
        if len(pts) < 3:
            continue
        grid.add_points(pts)
        strokes.append(Polyline(points=pts, is_hatch=False, is_closed=False))
    return strokes


def _sort_strokes_nn(strokes: List[Polyline]) -> List[Polyline]:
    """Greedy nearest-neighbour endpoint chaining with bidirectional stroke flipping."""
    n = len(strokes)
    if n <= 1:
        return strokes

    heads = np.array([s.points[0] for s in strokes], dtype=np.float32)
    tails = np.array([s.points[-1] for s in strokes], dtype=np.float32)
    used  = np.zeros(n, dtype=bool)

    ordered: List[Polyline] = [strokes[0]]
    used[0] = True
    cur     = tails[0]

    for _ in range(n - 1):
        dh   = np.sum((heads - cur) ** 2, axis=1)
        dt   = np.sum((tails - cur) ** 2, axis=1)
        dh[used] = np.inf
        dt[used] = np.inf
        ih   = int(np.argmin(dh))
        it   = int(np.argmin(dt))
        if dt[it] < dh[ih]:
            pts = list(strokes[it].points)
            pts.reverse()
            ordered.append(Polyline(points=pts, is_hatch=False, is_closed=False))
            cur = heads[it]
            used[it] = True
        else:
            ordered.append(strokes[ih])
            cur = tails[ih]
            used[ih] = True
    return ordered


class FlowFieldStrokeGenerator:
    """Generates evenly-spaced ETF engraving streamlines with tonal dropout and shadow cross-hatch."""

    def __init__(
        self,
        stroke_length_px: int = 24,
        smoothness: float = 3.5,
        density_threshold: float = 0.18,
        white_cutoff: int = 238,
        tonal_gamma: float = 1.15,
    ):
        self.stroke_length_px  = max(4, min(80, int(stroke_length_px)))
        self.smoothness        = max(0.5, min(15.0, float(smoothness)))
        self.density_threshold = max(0.05, min(0.85, float(density_threshold)))
        self.white_cutoff      = max(150, min(255, int(white_cutoff)))
        self.tonal_gamma       = max(0.4, min(3.0, float(tonal_gamma)))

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

        white_norm = max(0.05, float(self.white_cutoff) / 255.0)
        dark_map   = np.power(np.clip((white_norm - luma_f) / white_norm, 0.0, 1.0), self.tonal_gamma)
        if fg_mask is not None:
            dark_map[fg_mask == 0] = 0.0

        tx, ty         = _compute_etf_field(luma_f, self.smoothness, n_iters=3)
        max_half_steps = max(10, self.stroke_length_px)
        d_sep_min      = 3.8
        d_sep_max      = 7.5

        primary = _trace_etf_pass(
            tx, ty, dark_map, d_sep_min, d_sep_max, self.density_threshold, max_half_steps
        )
        # Second perpendicular ETF streamline pass inside deepest shadows (>= 0.75 darkness).
        cross = _trace_etf_pass(
            -ty, tx, dark_map, d_sep_min * 1.25, d_sep_min * 1.5, 0.75, max_half_steps
        )
        return _sort_strokes_nn(primary + cross)


def extract_flow_field_strokes_layer(
    rgb: np.ndarray,
    settings: PlotterSettings,
    luma_map: Optional[np.ndarray] = None,
    fg_mask: Optional[np.ndarray] = None,
) -> ColourLayer:
    """Run Flow-Field ETF Streamlines pass and return a single black ColourLayer."""
    gen = FlowFieldStrokeGenerator(
        stroke_length_px=settings.flow_stroke_length_px,
        smoothness=settings.flow_smoothness,
        density_threshold=settings.flow_density_threshold,
        white_cutoff=settings.raster_white_threshold,
        tonal_gamma=settings.tonal_gamma,
    )
    return ColourLayer(
        name="Flow-Field Strokes (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.12,
        outlines=gen.generate(rgb, luma_map=luma_map, fg_mask=fg_mask),
        regions=[],
    )
