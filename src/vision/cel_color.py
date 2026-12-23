"""Pass 2: Clean cel-shaded colour region extraction using CIELAB k-means clustering."""

from typing import List, Tuple

import cv2
import numpy as np

from src.core.settings import ColourLayer, FilledRegion, PlotterSettings, Point2D, Polyline


def _contour_to_points(cnt: np.ndarray, epsilon: float) -> List[Point2D]:
    approx = cv2.approxPolyDP(cnt, epsilon, True)
    pts = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(pts) >= 3 and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


def _is_too_light(rgb: Tuple[int, int, int], threshold: int) -> bool:
    r, g, b = rgb
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return lum >= float(threshold)


def extract_cel_color_layers(rgb: np.ndarray, settings: PlotterSettings) -> List[ColourLayer]:
    """Flatten gradients, cluster in CIELAB space, and extract clean cel-shaded regions."""
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    # Pre-smooth gradients while preserving colour boundaries.
    smooth = max(1, min(10, int(settings.raster_smoothing)))
    sp = 6 + smooth * 2
    sr = 12 + smooth * 4
    smoothed_bgr = cv2.pyrMeanShiftFiltering(bgr, sp=sp, sr=sr, maxLevel=1)

    # Cluster in perceptual CIELAB colour space.
    lab = cv2.cvtColor(smoothed_bgr, cv2.COLOR_BGR2LAB)
    k_req = max(1, min(12, int(settings.raster_max_colors)))
    k = k_req + (1 if settings.raster_ignore_white else 0)

    pixels_lab = lab.reshape((-1, 3)).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1.0)
    _, labels, centers_lab = cv2.kmeans(
        pixels_lab, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS
    )
    labels_2d = labels.reshape(rgb.shape[:2])

    # Convert cluster centers from LAB back to RGB for display and luminance sorting.
    centers_lab_u8 = np.clip(np.round(centers_lab), 0, 255).astype(np.uint8).reshape((1, k, 3))
    centers_rgb = cv2.cvtColor(centers_lab_u8, cv2.COLOR_LAB2RGB).reshape((k, 3))

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    min_area = float(settings.raster_min_area_px)
    layers: List[ColourLayer] = []

    for cluster_idx in range(k):
        r = int(centers_rgb[cluster_idx][0])
        g = int(centers_rgb[cluster_idx][1])
        b = int(centers_rgb[cluster_idx][2])

        if settings.raster_ignore_white and _is_too_light((r, g, b), settings.raster_white_threshold):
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

        outer_indices = [i for i in range(len(contours)) if hier[i][3] == -1]
        for idx in outer_indices:
            if cv2.contourArea(contours[idx]) < min_area:
                continue
            ext_pts = _contour_to_points(contours[idx], settings.raster_simplify_eps)
            if len(ext_pts) < 4:
                continue

            outlines.append(Polyline(points=ext_pts, is_hatch=False, is_closed=True))

            holes: List[List[Point2D]] = []
            child = hier[idx][2]
            while child != -1:
                if cv2.contourArea(contours[child]) >= min_area * 0.5:
                    hole_pts = _contour_to_points(contours[child], settings.raster_simplify_eps)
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
                    enabled=True,
                    shading_enabled=True,
                    outlines=outlines,
                    regions=regions,
                )
            )

    # Sort light to dark so darker fills plot after lighter fills.
    layers.sort(key=lambda lyr: lyr.luminance(), reverse=True)
    return layers[:k_req]
