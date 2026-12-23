"""PNG/JPEG raster-to-vector tracer using k-means colour quantization and contours."""

from typing import List, Tuple

import cv2
import numpy as np
from PIL import Image

from src.core.settings import ColourLayer, FilledRegion, PlotterSettings, Point2D, Polyline

MAX_TRACE_DIM = 900


def _load_rgb_array(image_path: str) -> np.ndarray:
    """Load an image via Pillow, flatten alpha onto white, and resize if very large."""
    img = Image.open(image_path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img).convert("RGB")
    else:
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > MAX_TRACE_DIM:
        scale = MAX_TRACE_DIM / float(max(w, h))
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    return np.array(img, dtype=np.uint8)


def _is_near_white(rgb: Tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return r >= 235 and g >= 235 and b >= 235


def _contour_to_points(cnt: np.ndarray, epsilon: float) -> List[Point2D]:
    approx = cv2.approxPolyDP(cnt, epsilon, True)
    pts = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


def trace_raster_image(image_path: str, settings: PlotterSettings) -> List[ColourLayer]:
    """Segment a PNG/JPEG with k-means and extract contours and filled regions."""
    rgb = _load_rgb_array(image_path)
    blurred = cv2.GaussianBlur(rgb, (3, 3), 0)

    k_req = max(1, min(12, int(settings.raster_max_colors)))
    # Add one extra cluster when ignoring white so background does not steal a pen colour.
    k = k_req + (1 if settings.raster_ignore_white else 0)

    pixels = blurred.reshape((-1, 3)).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1.0)
    _, labels, centers = cv2.kmeans(
        pixels, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS
    )
    labels_2d = labels.reshape(rgb.shape[:2])
    centers_u8 = np.clip(np.round(centers), 0, 255).astype(np.uint8)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    layers: List[ColourLayer] = []

    for cluster_idx in range(k):
        r, g, b = (
            int(centers_u8[cluster_idx][0]),
            int(centers_u8[cluster_idx][1]),
            int(centers_u8[cluster_idx][2]),
        )
        if settings.raster_ignore_white and _is_near_white((r, g, b)):
            continue

        mask = (labels_2d == cluster_idx).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        contours, hierarchy = cv2.findContours(
            mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
        )
        if not contours or hierarchy is None:
            continue

        hier = hierarchy[0]
        outlines: List[Polyline] = []
        regions: List[FilledRegion] = []

        # Map outer contour index -> list of hole point lists
        outer_indices = [i for i in range(len(contours)) if hier[i][3] == -1]
        for idx in outer_indices:
            area = cv2.contourArea(contours[idx])
            if area < settings.raster_min_area_px:
                continue
            ext_pts = _contour_to_points(contours[idx], settings.raster_simplify_eps)
            if len(ext_pts) < 4:
                continue

            outlines.append(Polyline(points=ext_pts, is_hatch=False, is_closed=True))

            holes: List[List[Point2D]] = []
            child = hier[idx][2]
            while child != -1:
                if cv2.contourArea(contours[child]) >= settings.raster_min_area_px * 0.5:
                    hole_pts = _contour_to_points(
                        contours[child], settings.raster_simplify_eps
                    )
                    if len(hole_pts) >= 4:
                        holes.append(hole_pts)
                        outlines.append(
                            Polyline(points=hole_pts, is_hatch=False, is_closed=True)
                        )
                child = hier[child][0]

            regions.append(FilledRegion(exterior=ext_pts, holes=holes))

        if outlines or regions:
            hex_color = f"#{r:02X}{g:02X}{b:02X}"
            layers.append(
                ColourLayer(
                    name=f"Colour {hex_color}",
                    hex_color=hex_color,
                    outlines=outlines,
                    regions=regions,
                )
            )

    # Sort light to dark so darker pens plot cleanly on top of lighter pens.
    layers.sort(key=lambda lyr: lyr.luminance(), reverse=True)
    return layers[:k_req]
