# @author Alexey Ivanov
"""Pass 1: Dedicated line-art extraction with bilateral denoising, thinning, and centerline tracing."""

import math
from typing import List, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline

# 8-connected neighbor offsets (ordered clockwise starting from N)
_N8 = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))


def zhang_suen_thin(binary: np.ndarray) -> np.ndarray:
    """Fast vectorized Zhang-Suen skeletonization returning 1-pixel centerlines (0/1 uint8)."""
    img = (binary > 0).astype(np.uint8)
    # Pad by 1 pixel so 3x3 slicing never goes out of bounds.
    img = np.pad(img, 1, mode="constant", constant_values=0)

    while True:
        changed = False
        for step in (0, 1):
            p2 = img[:-2, 1:-1]
            p3 = img[:-2, 2:]
            p4 = img[1:-1, 2:]
            p5 = img[2:, 2:]
            p6 = img[2:, 1:-1]
            p7 = img[2:, :-2]
            p8 = img[1:-1, :-2]
            p9 = img[:-2, :-2]
            center = img[1:-1, 1:-1]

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

            if step == 0:
                cond_a = (p2 * p4 * p6) == 0
                cond_b = (p4 * p6 * p8) == 0
            else:
                cond_a = (p2 * p4 * p8) == 0
                cond_b = (p2 * p6 * p8) == 0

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


def _trace_skeleton_polylines(
    skel: np.ndarray,
    simplify_eps: float,
    min_length_px: float,
) -> List[Polyline]:
    """Trace 1-pixel skeleton into simplified polylines, splitting cleanly at junctions."""
    h, w = skel.shape
    ys, xs = np.nonzero(skel)
    if len(ys) == 0:
        return []

    # Precompute neighbor degree for each foreground pixel
    deg = np.zeros_like(skel, dtype=np.uint8)
    for dy, dx in _N8:
        y0 = max(0, -dy)
        y1 = min(h, h - dy)
        x0 = max(0, -dx)
        x1 = min(w, w - dx)
        deg[y0:y1, x0:x1] += skel[y0 + dy : y1 + dy, x0 + dx : x1 + dx]

    visited = np.zeros_like(skel, dtype=bool)
    polylines: List[Polyline] = []

    def neighbors(r: int, c: int) -> List[Tuple[int, int]]:
        out: List[Tuple[int, int]] = []
        for dy, dx in _N8:
            nr, nc = r + dy, c + dx
            if 0 <= nr < h and 0 <= nc < w and skel[nr, nc] and not visited[nr, nc]:
                out.append((nr, nc))
        return out

    def walk_from(sr: int, sc: int) -> None:
        for nr, nc in neighbors(sr, sc):
            if visited[nr, nc]:
                continue
            pts_rc: List[Tuple[int, int]] = [(sr, sc), (nr, nc)]
            visited[sr, sc] = True
            visited[nr, nc] = True
            cr, cc = nr, nc

            while True:
                # Stop at junction pixels so branches become separate clean strokes.
                if deg[cr, cc] >= 3:
                    break
                nxt = neighbors(cr, cc)
                if not nxt:
                    break
                # Prefer non-diagonal step if multiple exist, else first unvisited neighbor.
                cr, cc = nxt[0]
                visited[cr, cc] = True
                pts_rc.append((cr, cc))

            if len(pts_rc) < 2:
                continue

            # Convert (row, col) -> (x, y)
            raw_pts = np.array([[c, r] for r, c in pts_rc], dtype=np.float32)
            # Check total arc length before simplifying
            diffs = np.diff(raw_pts, axis=0)
            arc_len = float(np.sum(np.hypot(diffs[:, 0], diffs[:, 1])))
            if arc_len < min_length_px:
                continue

            approx = cv2.approxPolyDP(raw_pts.reshape(-1, 1, 2), simplify_eps, False)
            pts: List[Point2D] = [(float(p[0][0]), float(p[0][1])) for p in approx]
            if len(pts) >= 2:
                is_closed = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 2.5
                polylines.append(Polyline(points=pts, is_hatch=False, is_closed=is_closed))

    # Pass 1: trace starting from endpoints (deg == 1) and junctions (deg >= 3)
    for r, c in zip(ys.tolist(), xs.tolist()):
        if deg[r, c] == 1 or deg[r, c] >= 3:
            walk_from(r, c)

    # Pass 2: trace any remaining closed loops (all pixels deg == 2)
    for r, c in zip(ys.tolist(), xs.tolist()):
        if not visited[r, c]:
            walk_from(r, c)

    return polylines


def extract_line_art(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Extract thin dark ink outlines into a single-stroke Line Art (Black) layer."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    filtered = cv2.bilateralFilter(gray, d=7, sigmaColor=40, sigmaSpace=40)

    # Sensitivity 1..15 maps to adaptive threshold constant C (higher sensitivity = lower C)
    sens = max(1, min(15, int(settings.line_art_sensitivity)))
    c_val = max(2, 18 - sens)

    # 1. Adaptive Gaussian threshold catches dark ink lines on uneven shading
    adap = cv2.adaptiveThreshold(
        filtered,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        11,
        c_val,
    )

    # 2. Difference of Gaussians catches crisp fine strokes (eyes, hair strands)
    g_small = cv2.GaussianBlur(filtered, (3, 3), 0.8)
    g_large = cv2.GaussianBlur(filtered, (9, 9), 2.5)
    dog = cv2.subtract(g_large, g_small)
    dog_thresh = max(3, 19 - sens)
    _, dog_mask = cv2.threshold(dog, dog_thresh, 255, cv2.THRESH_BINARY)

    # Combine adaptive + DoG, ignoring very bright highlights
    _, not_bright = cv2.threshold(filtered, 215, 255, cv2.THRESH_BINARY_INV)
    combined = cv2.bitwise_and(cv2.bitwise_or(adap, dog_mask), not_bright)

    # Remove tiny isolated 1-2px speckles before thinning
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2, 2))
    cleaned = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)

    skel = zhang_suen_thin(cleaned)
    simplify_eps = max(0.5, min(2.0, settings.raster_simplify_eps * 0.7))
    polylines = _trace_skeleton_polylines(
        skel,
        simplify_eps=simplify_eps,
        min_length_px=float(settings.line_art_min_length_px),
    )

    return ColourLayer(
        name="Line Art (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        outlines=polylines,
        regions=[],
    )
