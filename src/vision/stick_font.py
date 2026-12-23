# @author Alexey Ivanov
"""Single-stroke stick-font vector glyphs for Colour-by-Number plotting."""

from typing import Dict, List, Tuple

from src.core.settings import Point2D, Polyline

# Normalized [0..1] x [0..1] (x, y up) single-stroke polylines per character.
_GLYPHS: Dict[str, List[List[Point2D]]] = {
    "0": [[(0.15, 0.15), (0.15, 0.85), (0.85, 0.85), (0.85, 0.15), (0.15, 0.15)]],
    "1": [[(0.25, 0.72), (0.52, 0.95), (0.52, 0.05)], [(0.22, 0.05), (0.80, 0.05)]],
    "2": [[(0.15, 0.78), (0.35, 0.95), (0.72, 0.95), (0.85, 0.78), (0.85, 0.58), (0.15, 0.05), (0.88, 0.05)]],
    "3": [[(0.15, 0.85), (0.75, 0.95), (0.85, 0.72), (0.55, 0.52), (0.85, 0.30), (0.72, 0.05), (0.15, 0.15)]],
    "4": [[(0.75, 0.05), (0.75, 0.95), (0.15, 0.35), (0.90, 0.35)]],
    "5": [[(0.85, 0.95), (0.20, 0.95), (0.18, 0.55), (0.72, 0.55), (0.85, 0.35), (0.72, 0.05), (0.15, 0.12)]],
    "6": [[(0.78, 0.90), (0.35, 0.95), (0.15, 0.65), (0.15, 0.20), (0.35, 0.05), (0.75, 0.05), (0.85, 0.25), (0.75, 0.48), (0.15, 0.48)]],
    "7": [[(0.15, 0.95), (0.88, 0.95), (0.35, 0.05)]],
    "8": [[(0.30, 0.52), (0.18, 0.72), (0.30, 0.95), (0.70, 0.95), (0.82, 0.72), (0.70, 0.52), (0.30, 0.52), (0.15, 0.28), (0.30, 0.05), (0.70, 0.05), (0.85, 0.28), (0.70, 0.52)]],
    "9": [[(0.85, 0.52), (0.25, 0.52), (0.15, 0.75), (0.25, 0.95), (0.72, 0.95), (0.85, 0.75), (0.85, 0.25), (0.65, 0.05), (0.22, 0.08)]],
    "-": [[(0.20, 0.50), (0.80, 0.50)]],
}


def render_number_strokes(number: int, cx: float, cy: float, height: float) -> List[Polyline]:
    """Render a positive integer as single-stroke polylines centered at (cx, cy)."""
    text = str(number)
    if not text or height <= 0.0: return []

    char_w  = height * 0.62
    gap     = height * 0.22
    total_w = len(text) * char_w + max(0, len(text) - 1) * gap
    start_x = cx - total_w / 2.0
    base_y  = cy - height / 2.0

    polylines: List[Polyline] = []
    for idx, ch in enumerate(text):
        strokes = _GLYPHS.get(ch)
        if not strokes: continue
        ox = start_x + idx * (char_w + gap)
        for stroke in strokes:
            pts = [(ox + gx * char_w, base_y + gy * height) for gx, gy in stroke]
            if len(pts) >= 2:
                polylines.append(Polyline(points=pts, is_hatch=False, is_closed=False))

    return polylines
