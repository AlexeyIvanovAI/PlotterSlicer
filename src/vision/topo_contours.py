# @author Alexey Ivanov
"""Original Topographic / Iso-Contour Lines pass using smoothed luminance bands."""

from typing import List, Optional

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Point2D, Polyline


def _chaikin_closed(pts: List[Point2D]) -> List[Point2D]:
    """One pass of Chaikin corner-cutting for smooth closed topographic contours."""
    n = len(pts)
    if n < 3:
        return pts
    out: List[Point2D] = []
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        out.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
        out.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
    out.append(out[0])
    return out


class TopoContourGenerator:
    """Extracts multi-level smoothed luminance iso-contours like a topographic map."""

    def __init__(
        self,
        levels: int = 10,
        smoothness: float = 2.5,
        white_cutoff: int = 235,
        tonal_gamma: float = 1.15,
    ):
        self.levels       = max(3, min(20, int(levels)))
        self.smoothness   = max(0.5, min(10.0, float(smoothness)))
        self.white_cutoff = max(150, min(255, int(white_cutoff)))
        self.tonal_gamma  = max(0.4, min(3.0, float(tonal_gamma)))

    def generate(
        self,
        rgb: np.ndarray,
        luma_map: Optional[np.ndarray] = None,
        fg_mask: Optional[np.ndarray] = None,
    ) -> List[Polyline]:
        if luma_map is None:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        else:
            gray = np.clip(np.round(luma_map * 255.0), 0, 255).astype(np.uint8)
        smoothed = cv2.GaussianBlur(gray, (0, 0), self.smoothness)
        fg_vals  = smoothed[fg_mask > 0] if fg_mask is not None else smoothed.ravel()
        if fg_vals.size < 16:
            return []
        lo       = max(12, int(np.percentile(fg_vals, 2)))
        hi       = min(self.white_cutoff - 2, int(np.percentile(fg_vals, 97)))
        if hi <= lo + 8:
            return []

        t_lin      = np.linspace(0.0, 1.0, self.levels)
        thresholds = lo + (hi - lo) * np.power(t_lin, 1.0 / self.tonal_gamma)
        outlines: List[Polyline] = []
        clearance  = np.zeros(smoothed.shape, dtype=np.uint8)

        for thr in thresholds:
            mask = (smoothed <= thr).astype(np.uint8) * 255
            if fg_mask is not None:
                mask[fg_mask == 0] = 0
            contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                if cv2.arcLength(cnt, True) < 18.0:
                    continue
                approx = cv2.approxPolyDP(cnt, 0.55, True)
                pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
                if len(pts) < 3:
                    continue
                # Enforce ~0.60-0.70 mm clearance so steep edges do not stack into solid ink blobs.
                sample = pts[::max(1, len(pts) // 16)]
                blocked_hits = sum(1 for px, py in sample if clearance[int(round(py)), int(round(px))] > 0)
                if blocked_hits > len(sample) * 0.65:
                    continue
                arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(clearance, [arr], isClosed=True, color=255, thickness=4)
                outlines.append(Polyline(points=_chaikin_closed(pts), is_hatch=False, is_closed=True))
        return outlines


def extract_topo_contours_layer(
    rgb: np.ndarray,
    settings: PlotterSettings,
    luma_map: Optional[np.ndarray] = None,
    fg_mask: Optional[np.ndarray] = None,
) -> ColourLayer:
    """Run Topographic Iso-Contours pass and return a single black ColourLayer."""
    gen = TopoContourGenerator(
        levels=settings.topo_levels,
        smoothness=settings.topo_smoothness,
        white_cutoff=settings.raster_white_threshold,
        tonal_gamma=settings.tonal_gamma,
    )
    return ColourLayer(
        name="Topo Contours (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb, luma_map=luma_map, fg_mask=fg_mask),
        regions=[],
    )
