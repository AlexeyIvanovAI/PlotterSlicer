# @author Alexey Ivanov
"""Original Topographic / Iso-Contour Lines pass using smoothed luminance bands."""

from typing import List

import cv2
import numpy as np

from src.core.settings import ColourLayer, PlotterSettings, Polyline


class TopoContourGenerator:
    """Extracts multi-level smoothed luminance iso-contours like a topographic map."""

    def __init__(
        self,
        levels: int = 8,
        smoothness: float = 3.0,
        white_cutoff: int = 235,
    ):
        self.levels       = max(3, min(20, int(levels)))
        self.smoothness   = max(0.5, min(10.0, float(smoothness)))
        self.white_cutoff = max(150, min(255, int(white_cutoff)))

    def generate(self, rgb: np.ndarray) -> List[Polyline]:
        gray     = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        smoothed = cv2.GaussianBlur(gray, (0, 0), self.smoothness)
        lo       = max(15, int(np.percentile(smoothed, 3)))
        hi       = min(self.white_cutoff, int(np.percentile(smoothed, 97)))
        if hi <= lo + 8:
            return []

        thresholds = np.linspace(float(lo), float(hi), self.levels)
        outlines: List[Polyline] = []

        for thr in thresholds:
            mask = (smoothed <= thr).astype(np.uint8) * 255
            contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                if cv2.arcLength(cnt, True) < 12.0:
                    continue
                approx = cv2.approxPolyDP(cnt, 1.2, True)
                pts    = [(float(p[0][0]), float(p[0][1])) for p in approx]
                if len(pts) < 3:
                    continue
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                outlines.append(Polyline(points=pts, is_hatch=False, is_closed=True))
        return outlines


def extract_topo_contours_layer(rgb: np.ndarray, settings: PlotterSettings) -> ColourLayer:
    """Run Topographic Iso-Contours pass and return a single black ColourLayer."""
    gen = TopoContourGenerator(
        levels=settings.topo_levels,
        smoothness=settings.topo_smoothness,
        white_cutoff=settings.raster_white_threshold,
    )
    return ColourLayer(
        name="Topo Contours (Black)",
        hex_color="#111111",
        enabled=True,
        shading_enabled=False,
        draw_outlines=True,
        mean_luminance=0.14,
        outlines=gen.generate(rgb),
        regions=[],
    )
