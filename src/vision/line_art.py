# @author Alexey Ivanov
"""Stage A: Crisp grayscale line-art extraction with gap bridging and thinning."""

import math
from typing import List, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline

_N8 = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))


def zhang_suen_thin(binary: np.ndarray) -> np.ndarray:
    """Fast vectorized Zhang-Suen skeletonization returning 1-pixel centerlines."""
    img = np.pad((binary > 0).astype(np.uint8), 1, mode="constant", constant_values=0)

    while True:
        changed = False
        for step in (0, 1):
            p2, p3, p4 = img[:-2, 1:-1], img[:-2, 2:], img[1:-1, 2:]
            p5, p6, p7 = img[2:, 2:], img[2:, 1:-1], img[2:, :-2]
            p8, p9     = img[1:-1, :-2], img[:-2, :-2]
            center     = img[1:-1, 1:-1]

            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            transitions = (
                ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
                + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
                + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
                + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
                + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
                + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
                + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
            )
            cond_a = (p2 * p4 * p6) == 0 if step == 0 else (p2 * p4 * p8) == 0
            cond_b = (p4 * p6 * p8) == 0 if step == 0 else (p2 * p6 * p8) == 0

            to_delete = (
                (center == 1)
                & (neighbors >= 2)
                & (neighbors <= 6)
                & (transitions == 1)
                & cond_a
                & cond_b
            )
            if np.any(to_delete):
                img[1:-1, 1:-1][to_delete] = 0
                changed = True
        if not changed:
            break

    return img[1:-1, 1:-1]


def _compute_degree_map(skel: np.ndarray) -> np.ndarray:
    h, w = skel.shape
    deg  = np.zeros_like(skel, dtype=np.uint8)
    for dy, dx in _N8:
        y0, y1 = max(0, -dy), min(h, h - dy)
        x0, x1 = max(0, -dx), min(w, w - dx)
        deg[y0:y1, x0:x1] += skel[y0 + dy : y1 + dy, x0 + dx : x1 + dx]
    return deg


def _next_unvisited(skel: np.ndarray, visited: np.ndarray, r: int, c: int) -> List[Tuple[int, int]]:
    h, w = skel.shape
    out: List[Tuple[int, int]] = []
    for dy, dx in _N8:
        nr, nc = r + dy, c + dx
        if 0 <= nr < h and 0 <= nc < w and skel[nr, nc] and not visited[nr, nc]:
            out.append((nr, nc))
    return out


def _walk_branch(
    skel: np.ndarray, deg: np.ndarray, visited: np.ndarray, sr: int, sc: int, nr: int, nc: int
) -> List[Tuple[int, int]]:
    pts_rc: List[Tuple[int, int]] = [(sr, sc), (nr, nc)]
    visited[sr, sc] = True
    visited[nr, nc] = True
    cr, cc = nr, nc

    while True:
        if deg[cr, cc] >= 3:
            break
        nxt = _next_unvisited(skel, visited, cr, cc)
        if not nxt:
            break
        cr, cc = nxt[0]
        visited[cr, cc] = True
        pts_rc.append((cr, cc))
    return pts_rc


def _simplify_branch(pts_rc: List[Tuple[int, int]], eps: float, min_len: float) -> Polyline | None:
    if len(pts_rc) < 2: return None
    raw_pts = np.array([[c, r] for r, c in pts_rc], dtype=np.float32)
    diffs   = np.diff(raw_pts, axis=0)
    if float(np.sum(np.hypot(diffs[:, 0], diffs[:, 1]))) < min_len:
        return None

    approx = cv2.approxPolyDP(raw_pts.reshape(-1, 1, 2), eps, False)
    pts: List[Point2D] = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) < 2: return None

    is_closed = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 2.5
    return Polyline(points=pts, is_hatch=False, is_closed=is_closed)


def _trace_skeleton_polylines(
    skel: np.ndarray, simplify_eps: float, min_length_px: float
) -> List[Polyline]:
    ys, xs = np.nonzero(skel)
    if len(ys) == 0: return []

    deg     = _compute_degree_map(skel)
    visited = np.zeros_like(skel, dtype=bool)
    polylines: List[Polyline] = []

    def trace_from(sr: int, sc: int) -> None:
        for nr, nc in _next_unvisited(skel, visited, sr, sc):
            if visited[nr, nc]: continue
            pts_rc = _walk_branch(skel, deg, visited, sr, sc, nr, nc)
            poly   = _simplify_branch(pts_rc, simplify_eps, min_length_px)
            if poly is not None:
                polylines.append(poly)

    # Trace open branches from endpoints/junctions first, then remaining closed loops.
    for r, c in zip(ys.tolist(), xs.tolist()):
        if deg[r, c] == 1 or deg[r, c] >= 3:
            trace_from(r, c)
    for r, c in zip(ys.tolist(), xs.tolist()):
        if not visited[r, c]:
            trace_from(r, c)

    return polylines


def _drop_tiny_components(mask: np.ndarray, min_pixels: int = 6) -> np.ndarray:
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = np.zeros_like(mask)
    for lbl in range(1, num):
        if stats[lbl, cv2.CC_STAT_AREA] >= min_pixels:
            out[labels == lbl] = 255
    return out


def extract_line_art(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Extract crisp continuous black ink strokes from grayscale luminance."""
    gray     = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    filtered = cv2.bilateralFilter(gray, d=5, sigmaColor=25, sigmaSpace=25)

    sens     = max(1, min(15, int(settings.line_art_sensitivity)))
    c_val    = max(2, 13 - sens)
    dog_thr  = max(2.0, 12.0 - sens * 0.65)

    # Adaptive local threshold + DoG catches thin dark lines over both light and dark regions.
    adap = cv2.adaptiveThreshold(
        filtered, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 13, c_val
    )
    g_small = cv2.GaussianBlur(filtered, (0, 0), 0.7)
    g_large = cv2.GaussianBlur(filtered, (0, 0), 2.2)
    dog     = g_large.astype(np.float32) - g_small.astype(np.float32)
    dog_mask = (dog > dog_thr).astype(np.uint8) * 255

    combined = cv2.bitwise_or(adap, dog_mask)
    # Bridge tiny 1-2px gaps so lines stay continuous before skeletonization.
    kernel   = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    bridged  = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)
    cleaned  = _drop_tiny_components(bridged, min_pixels=8)

    skel      = zhang_suen_thin(cleaned)
    eps       = max(0.45, min(1.2, settings.raster_simplify_eps * 0.45))
    polylines = _trace_skeleton_polylines(
        skel, simplify_eps=eps, min_length_px=float(settings.line_art_min_length_px)
    )

    return ColourLayer(
        name="Line Art (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        outlines=polylines,
        regions=[],
    )
