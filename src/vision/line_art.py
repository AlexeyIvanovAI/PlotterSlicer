# @author Alexey Ivanov
"""Stage A: Texture-suppressed, spur-pruned, Chaikin-smoothed line-art extractor."""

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


def _walk_spur(
    skel: np.ndarray, deg: np.ndarray, sr: int, sc: int, max_len: int
) -> List[Tuple[int, int]]:
    """Walk from a deg==1 endpoint; return pixels to prune if it hits a junction within max_len."""
    path: List[Tuple[int, int]] = [(sr, sc)]
    seen = {(sr, sc)}
    cr, cc = sr, sc
    h, w   = skel.shape

    for _ in range(max_len):
        nxt = [
            (cr + dy, cc + dx)
            for dy, dx in _N8
            if 0 <= cr + dy < h and 0 <= cc + dx < w
            and skel[cr + dy, cc + dx]
            and (cr + dy, cc + dx) not in seen
        ]
        if not nxt: return []
        nr, nc = nxt[0]
        if deg[nr, nc] >= 3:
            return path
        if deg[nr, nc] == 1:
            return []  # isolated short feature (e.g. pupil/mouth), keep it
        path.append((nr, nc))
        seen.add((nr, nc))
        cr, cc = nr, nc

    return []


def _prune_skeleton_spurs(skel: np.ndarray, max_spur_px: int) -> np.ndarray:
    """Shave short dead-end whiskers attached to junctions without deleting standalone strokes."""
    out = skel.copy()
    for _ in range(2):
        deg    = _compute_degree_map(out)
        ys, xs = np.nonzero((out == 1) & (deg == 1))
        if len(ys) == 0: break
        pruned = False
        for sr, sc in zip(ys.tolist(), xs.tolist()):
            spur = _walk_spur(out, deg, sr, sc, max_spur_px)
            if not spur: continue
            for r, c in spur:
                out[r, c] = 0
            pruned = True
        if not pruned: break
    return out


def _pick_straightest(
    candidates: List[Tuple[int, int]], pts_rc: List[Tuple[int, int]]
) -> Tuple[int, int]:
    if len(candidates) == 1 or len(pts_rc) < 2:
        return candidates[0]

    back = min(len(pts_rc) - 1, 4)
    vr   = float(pts_rc[-1][0] - pts_rc[-1 - back][0])
    vc   = float(pts_rc[-1][1] - pts_rc[-1 - back][1])
    vlen = math.hypot(vr, vc)
    if vlen < 1e-6: return candidates[0]

    cr, cc    = pts_rc[-1]
    best_cand = candidates[0]
    best_dot  = -2.0
    for nr, nc in candidates:
        dr, dc = float(nr - cr), float(nc - cc)
        dot    = (vr * dr + vc * dc) / (vlen * math.hypot(dr, dc))
        if dot > best_dot:
            best_dot, best_cand = dot, (nr, nc)
    return best_cand


def _walk_branch(
    skel: np.ndarray, visited: np.ndarray, sr: int, sc: int, nr: int, nc: int
) -> List[Tuple[int, int]]:
    pts_rc: List[Tuple[int, int]] = [(sr, sc), (nr, nc)]
    visited[sr, sc] = True
    visited[nr, nc] = True
    cr, cc = nr, nc

    while True:
        nxt = _next_unvisited(skel, visited, cr, cc)
        if not nxt: break
        cr, cc = _pick_straightest(nxt, pts_rc)
        visited[cr, cc] = True
        pts_rc.append((cr, cc))
    return pts_rc


def _trace_raw_chains(skel: np.ndarray) -> List[List[Point2D]]:
    ys, xs = np.nonzero(skel)
    if len(ys) == 0: return []

    deg     = _compute_degree_map(skel)
    visited = np.zeros_like(skel, dtype=bool)
    chains: List[List[Point2D]] = []

    def trace_from(sr: int, sc: int) -> None:
        for nr, nc in _next_unvisited(skel, visited, sr, sc):
            if visited[nr, nc]: continue
            pts_rc = _walk_branch(skel, visited, sr, sc, nr, nc)
            if len(pts_rc) >= 2:
                chains.append([(float(c), float(r)) for r, c in pts_rc])

    for r, c in zip(ys.tolist(), xs.tolist()):
        if deg[r, c] == 1: trace_from(r, c)
    for r, c in zip(ys.tolist(), xs.tolist()):
        if deg[r, c] >= 3 and not visited[r, c]: trace_from(r, c)
    for r, c in zip(ys.tolist(), xs.tolist()):
        if not visited[r, c]: trace_from(r, c)

    return chains


def _find_best_stitch(
    chains: List[List[Point2D]], src_idx: int, max_gap: float
) -> Tuple[int, bool, bool]:
    src       = chains[src_idx]
    best_idx  = -1
    best_dist = max_gap
    best_rs   = best_rd = False

    for j in range(len(chains)):
        if j == src_idx or not chains[j]: continue
        dst   = chains[j]
        pairs = (
            (src[-1], dst[0],  False, False),
            (src[-1], dst[-1], False, True),
            (src[0],  dst[0],  True,  False),
            (src[0],  dst[-1], True,  True),
        )
        for p_a, p_b, rs, rd in pairs:
            d = math.hypot(p_a[0] - p_b[0], p_a[1] - p_b[1])
            if d < best_dist:
                best_dist, best_idx, best_rs, best_rd = d, j, rs, rd

    return best_idx, best_rs, best_rd


def _stitch_chains(chains: List[List[Point2D]], max_gap: float) -> List[List[Point2D]]:
    pool = [list(c) for c in chains if len(c) >= 2]
    i    = 0
    while i < len(pool):
        if not pool[i]:
            i += 1
            continue
        j, rev_s, rev_d = _find_best_stitch(pool, i, max_gap)
        if j < 0:
            i += 1
            continue
        a = list(reversed(pool[i])) if rev_s else pool[i]
        b = list(reversed(pool[j])) if rev_d else pool[j]
        pool[i] = a + b
        pool[j] = []
    return [c for c in pool if len(c) >= 2]


def _chaikin_smooth(pts: List[Point2D], is_closed: bool, iterations: int = 2) -> List[Point2D]:
    """Smooth jagged pixel polylines via Chaikin corner cutting, pinning open endpoints."""
    if len(pts) < 3 or iterations <= 0: return pts
    cur = list(pts)
    for _ in range(iterations):
        if len(cur) < 3: break
        nxt: List[Point2D] = [] if is_closed else [cur[0]]
        limit = len(cur) if is_closed else len(cur) - 1
        for i in range(limit):
            p0 = cur[i]
            p1 = cur[(i + 1) % len(cur)]
            nxt.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
            nxt.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
        if not is_closed:
            nxt.append(cur[-1])
        cur = nxt
    return cur


def _simplify_and_rescale(
    chains: List[List[Point2D]], eps: float, min_len: float, inv_scale: float
) -> List[Polyline]:
    out: List[Polyline] = []
    for pts in chains:
        arr   = np.array(pts, dtype=np.float32)
        diffs = np.diff(arr, axis=0)
        if float(np.sum(np.hypot(diffs[:, 0], diffs[:, 1]))) < min_len:
            continue
        approx = cv2.approxPolyDP(arr.reshape(-1, 1, 2), eps, False)
        scaled = [(float(p[0][0]) * inv_scale, float(p[0][1]) * inv_scale) for p in approx]
        if len(scaled) < 2: continue
        is_closed = math.hypot(scaled[0][0] - scaled[-1][0], scaled[0][1] - scaled[-1][1]) <= 2.0
        smoothed  = _chaikin_smooth(scaled, is_closed=is_closed, iterations=2)
        out.append(Polyline(points=smoothed, is_closed=is_closed))
    return out


def _drop_tiny_components(mask: np.ndarray, min_pixels: int = 10) -> np.ndarray:
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = np.zeros_like(mask)
    for lbl in range(1, num):
        if stats[lbl, cv2.CC_STAT_AREA] >= min_pixels:
            out[labels == lbl] = 255
    return out


def extract_line_art(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Extract texture-cleaned, spur-pruned, Chaikin-smoothed ink strokes."""
    h, w  = rgb.shape[:2]
    scale = 2.0 if max(h, w) < 1400 else 1.0
    work  = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC) if scale > 1.0 else rgb

    # 1. Edge-preserving texture suppression melts concrete grime & foliage noise.
    tc = max(0, min(10, int(settings.line_art_texture_cleanup)))
    if tc > 0:
        sigma_s = float(15 + tc * 6)
        sigma_r = 0.08 + tc * 0.025
        work    = cv2.edgePreservingFilter(work, flags=cv2.RECURS_FILTER, sigma_s=sigma_s, sigma_r=sigma_r)

    gray     = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
    filtered = cv2.bilateralFilter(gray, d=5, sigmaColor=20, sigmaSpace=20)
    sens     = max(1, min(15, int(settings.line_art_sensitivity)))

    # 2. Ink-dodge + Canny hysteresis edges.
    blur_bg  = cv2.GaussianBlur(filtered, (0, 0), 7.0 * scale)
    dodge    = cv2.divide(filtered, blur_bg, scale=255)
    dodge_th = min(249, 228 + int(sens * 1.4))
    ink_mask = (dodge < dodge_th).astype(np.uint8) * 255

    med      = float(np.median(filtered))
    high_thr = max(35.0, min(180.0, (1.0 - (sens - 7) * 0.05) * 0.85 * med))
    canny    = cv2.Canny(filtered, 0.38 * high_thr, high_thr)

    combined = cv2.bitwise_or(ink_mask, canny)
    kernel   = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    bridged  = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)
    cleaned  = _drop_tiny_components(bridged, min_pixels=int(8 * scale))

    # 3. Thin, prune junction whiskers, trace straightest paths, stitch & smooth.
    skel     = zhang_suen_thin(cleaned)
    pruned   = _prune_skeleton_spurs(skel, max_spur_px=int(4 * scale))
    chains   = _trace_raw_chains(pruned)
    stitched = _stitch_chains(chains, max_gap=4.5 * scale)

    polylines = _simplify_and_rescale(
        stitched,
        eps=1.1,
        min_len=float(settings.line_art_min_length_px) * scale,
        inv_scale=1.0 / scale,
    )

    return ColourLayer(
        name="Line Art (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        outlines=polylines,
        regions=[],
    )
