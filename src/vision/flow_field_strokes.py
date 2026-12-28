# @author Alexey Ivanov
"""Van Gogh style Flow-Field Strokes pass using structure tensor ETF and greedy ink subtraction."""

import math
from typing import List, Optional, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


def _compute_tangent_field(
    gray_f: np.ndarray, smoothness: float, fallback_deg: float = 45.0
) -> Tuple[np.ndarray, np.ndarray]:
    """Return unit edge-tangent (tx, ty) arrays rotated 90 deg from smoothed Sobel gradients."""
    gx  = cv2.Sobel(gray_f, cv2.CV_32F, 1, 0, ksize=3)
    gy  = cv2.Sobel(gray_f, cv2.CV_32F, 0, 1, ksize=3)
    sig = max(0.5, float(smoothness))

    jxx = cv2.GaussianBlur(gx * gx, (0, 0), sig)
    jxy = cv2.GaussianBlur(gx * gy, (0, 0), sig)
    jyy = cv2.GaussianBlur(gy * gy, (0, 0), sig)

    theta_g = 0.5 * np.arctan2(2.0 * jxy, jxx - jyy)
    theta_t = theta_g + 0.5 * math.pi
    tx = np.cos(theta_t).astype(np.float32)
    ty = np.sin(theta_t).astype(np.float32)

    # Flat-black / zero-gradient fallback with gentle spatial drift so solid areas still fill.
    trace = jxx + jyy
    flat  = trace < 1e-4
    if np.any(flat):
        h, w    = gray_f.shape
        yy, xx  = np.mgrid[0:h, 0:w].astype(np.float32)
        base_r  = math.radians(fallback_deg)
        drift   = base_r + 0.22 * np.sin(xx * 0.04 + yy * 0.03)
        tx[flat] = np.cos(drift[flat])
        ty[flat] = np.sin(drift[flat])

    return tx, ty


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


def _march_half_stroke(
    x0: float,
    y0: float,
    dir_sign: float,
    tx: np.ndarray,
    ty: np.ndarray,
    canvas: np.ndarray,
    n_steps: int,
    step_px: float,
    stop_thr: float,
) -> List[Point2D]:
    """Trace one half of a curved stroke from (x0, y0) using RK2 midpoint integration."""
    h, w  = canvas.shape
    pts: List[Point2D] = []
    x, y  = x0, y0
    rx, ry = _sample_vec(tx, ty, x, y, 1.0, 0.0)
    rx, ry = rx * dir_sign, ry * dir_sign
    dry_hits = 0

    for _ in range(n_steps):
        vx1, vy1 = _sample_vec(tx, ty, x, y, rx, ry)
        mx, my   = x + 0.5 * step_px * vx1, y + 0.5 * step_px * vy1
        if mx < 0.0 or mx >= w or my < 0.0 or my >= h:
            break
        vx2, vy2 = _sample_vec(tx, ty, mx, my, vx1, vy1)
        nx, ny   = x + step_px * vx2, y + step_px * vy2
        if nx < 0.0 or nx >= w or ny < 0.0 or ny >= h:
            break
        pts.append((nx, ny))
        rx, ry = vx2, vy2
        x, y   = nx, ny
        if float(canvas[int(y), int(x)]) < stop_thr:
            dry_hits += 1
            if dry_hits >= 2:
                break
        else:
            dry_hits = 0
    return pts


def _trace_bidirectional_stroke(
    x0: float,
    y0: float,
    tx: np.ndarray,
    ty: np.ndarray,
    canvas: np.ndarray,
    length_px: int,
    stop_thr: float,
) -> List[Point2D]:
    step_px = 2.0
    half_n  = max(1, int(round((float(length_px) * 0.5) / step_px)))
    fwd     = _march_half_stroke(x0, y0, 1.0, tx, ty, canvas, half_n, step_px, stop_thr)
    bwd     = _march_half_stroke(x0, y0, -1.0, tx, ty, canvas, half_n, step_px, stop_thr)
    bwd.reverse()
    return bwd + [(x0, y0)] + fwd


def _subtract_stroke(canvas: np.ndarray, pts: List[Point2D], erase_amt: float, pen_radius: int) -> None:
    arr  = np.array([[int(round(px)), int(round(py))] for px, py in pts], dtype=np.int32).reshape((-1, 1, 2))
    mask = np.zeros(canvas.shape, dtype=np.uint8)
    cv2.polylines(mask, [arr], isClosed=False, color=255, thickness=max(1, pen_radius * 2))
    canvas[mask > 0] = np.maximum(0.0, canvas[mask > 0] - erase_amt)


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


def _collect_seed_candidates(canvas: np.ndarray, threshold: float, cell: int) -> List[Tuple[int, int, float]]:
    """Sample the darkest pixel in each cell x cell block above threshold, sorted darkest-first."""
    h, w = canvas.shape
    seeds: List[Tuple[int, int, float]] = []
    for y0 in range(0, h, cell):
        y1 = min(h, y0 + cell)
        for x0 in range(0, w, cell):
            x1  = min(w, x0 + cell)
            sub = canvas[y0:y1, x0:x1]
            idx = int(np.argmax(sub))
            val = float(sub.flat[idx])
            if val >= threshold:
                sy = y0 + idx // (x1 - x0)
                sx = x0 + idx % (x1 - x0)
                seeds.append((sx, sy, val))
    seeds.sort(key=lambda item: item[2], reverse=True)
    return seeds


class FlowFieldStrokeGenerator:
    """Generates painterly curved strokes along smoothed image edge tangents."""

    def __init__(
        self,
        stroke_length_px: int = 18,
        smoothness: float = 4.0,
        density_threshold: float = 0.25,
        white_cutoff: int = 235,
    ):
        self.stroke_length_px  = max(4, min(80, int(stroke_length_px)))
        self.smoothness        = max(0.5, min(15.0, float(smoothness)))
        self.density_threshold = max(0.05, min(0.85, float(density_threshold)))
        self.white_cutoff      = max(150, min(255, int(white_cutoff)))

    def generate(self, rgb: np.ndarray) -> List[Polyline]:
        gray      = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray_f    = gray.astype(np.float32) / 255.0
        tx, ty    = _compute_tangent_field(gray_f, self.smoothness)
        canvas    = (1.0 - gray_f).astype(np.float32)
        canvas[gray >= self.white_cutoff] = 0.0

        h, w       = gray.shape
        max_strokes = max(600, min(6500, int((w * h) / 140)))
        erase_amt  = max(0.28, 0.55 - 0.25 * (1.0 - self.density_threshold))
        pen_radius = 2 if max(h, w) >= 500 else 1
        raw_strokes: List[Polyline] = []

        for cell in (6, 4, 3):
            if len(raw_strokes) >= max_strokes:
                break
            seeds = _collect_seed_candidates(canvas, self.density_threshold, cell)
            for sx, sy, _ in seeds:
                if len(raw_strokes) >= max_strokes:
                    break
                if float(canvas[sy, sx]) < self.density_threshold:
                    continue
                pts = _trace_bidirectional_stroke(
                    float(sx), float(sy), tx, ty, canvas, self.stroke_length_px, self.density_threshold * 0.45
                )
                if len(pts) < 2:
                    continue
                _subtract_stroke(canvas, pts, erase_amt, pen_radius)
                raw_strokes.append(Polyline(points=pts, is_hatch=False, is_closed=False))

        return _sort_strokes_nn(raw_strokes)


def extract_flow_field_strokes_layer(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Run Flow-Field Strokes pass and return a single black ColourLayer."""
    gen = FlowFieldStrokeGenerator(
        stroke_length_px=settings.flow_stroke_length_px,
        smoothness=settings.flow_smoothness,
        density_threshold=settings.flow_density_threshold,
        white_cutoff=settings.raster_white_threshold,
    )
    outlines = gen.generate(rgb)
    return ColourLayer(
        name="Flow-Field Strokes (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.12,
        outlines=outlines,
        regions=[],
    )
