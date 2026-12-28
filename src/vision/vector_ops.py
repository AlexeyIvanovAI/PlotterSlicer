# @author Alexey Ivanov
"""Pure vector-layer editing engine with undo/redo, polygon/lasso regions, strokes, shapes, and eraser."""

import copy
import math
from typing import List, Optional

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon

from src.core.region_ops import add_custom_color_layer
from src.core.settings import ColourLayer, FilledRegion, Point2D, Polyline
from src.vision.cel_color import _chaikin_smooth_closed


def _next_region_id(layers: List[ColourLayer]) -> int:
    best = 0
    for lyr in layers:
        for reg in lyr.regions:
            if reg.region_id > best:
                best = reg.region_id
    return best + 1


def _simplify_lasso(pts: List[Point2D], eps: float = 1.8) -> List[Point2D]:
    if len(pts) < 4: return pts
    arr    = np.array(pts, dtype=np.float32).reshape((-1, 1, 2))
    approx = cv2.approxPolyDP(arr, eps, True)
    out    = [(float(p[0][0]), float(p[0][1])) for p in approx]
    if len(out) >= 3 and out[0] != out[-1]:
        out.append(out[0])
    return _chaikin_smooth_closed(out, iterations=1) if len(out) >= 4 else out


def _region_center_and_radius(pts: List[Point2D]) -> tuple[Point2D, float]:
    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        return pts[0], 0.0
    rep  = poly.representative_point()
    dist = poly.exterior.distance(rep)
    return (float(rep.x), float(rep.y)), float(dist)


def _shape_points(kind: str, p0: Point2D, p1: Point2D) -> List[Point2D]:
    x0, y0 = min(p0[0], p1[0]), min(p0[1], p1[1])
    x1, y1 = max(p0[0], p1[0]), max(p0[1], p1[1])
    if x1 - x0 < 1.0 or y1 - y0 < 1.0:
        return []
    if kind == "rect":
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    steps  = 36
    pts    = [
        (cx + rx * math.cos(2.0 * math.pi * i / steps), cy + ry * math.sin(2.0 * math.pi * i / steps))
        for i in range(steps)
    ]
    pts.append(pts[0])
    return pts


def _pts_aabb(pts: List[Point2D]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _aabb_overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _get_poly_aabb(poly: Polyline) -> tuple[float, float, float, float]:
    cached = getattr(poly, "_aabb_cache", None)
    if cached is not None and cached[0] == len(poly.points):
        return cached[1]
    box = _pts_aabb(poly.points)
    setattr(poly, "_aabb_cache", (len(poly.points), box))
    return box


def _get_reg_aabb(reg: FilledRegion) -> tuple[float, float, float, float]:
    cached = getattr(reg, "_aabb_cache", None)
    if cached is not None and cached[0] == len(reg.exterior):
        return cached[1]
    box = _pts_aabb(reg.exterior)
    setattr(reg, "_aabb_cache", (len(reg.exterior), box))
    return box


def _erase_from_layer(lyr: ColourLayer, eraser_geom) -> bool:
    kept_outlines: List[Polyline]     = []
    kept_regions:  List[FilledRegion] = []
    removed = False
    eb      = eraser_geom.bounds

    for poly in lyr.outlines:
        if len(poly.points) >= 2 and _aabb_overlaps(_get_poly_aabb(poly), eb) and LineString(poly.points).intersects(eraser_geom):
            removed = True
        else:
            kept_outlines.append(poly)

    for reg in lyr.regions:
        if len(reg.exterior) >= 3 and _aabb_overlaps(_get_reg_aabb(reg), eb):
            pg = Polygon(reg.exterior, [h for h in reg.holes if len(h) >= 3])
            if not pg.is_valid: pg = pg.buffer(0)
            if not pg.is_empty and pg.intersects(eraser_geom):
                removed = True
                continue
        kept_regions.append(reg)

    if removed:
        lyr.outlines = kept_outlines
        lyr.regions  = kept_regions
    return removed


class VectorEditorState:
    """In-memory vector layer editor with bounded deep-copy undo/redo history."""

    def __init__(self, layers: List[ColourLayer], max_history: int = 25):
        self.layers:      List[ColourLayer]       = copy.deepcopy(layers)
        self.max_history: int                     = max(1, int(max_history))
        self._undo:       List[List[ColourLayer]] = []
        self._redo:       List[List[ColourLayer]] = []

    def push_snapshot(self) -> None:
        self._undo.append(copy.deepcopy(self.layers))
        if len(self._undo) > self.max_history:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo: return False
        self._redo.append(copy.deepcopy(self.layers))
        self.layers = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo: return False
        self._undo.append(copy.deepcopy(self.layers))
        self.layers = self._redo.pop()
        return True

    def add_layer(self, hex_color: str, name: str) -> int:
        self.push_snapshot()
        return add_custom_color_layer(self.layers, hex_color, name)

    def add_polygon_region(
        self, layer_idx: int, pts: List[Point2D], smooth: bool = False
    ) -> bool:
        if not (0 <= layer_idx < len(self.layers)) or len(pts) < 3:
            return False
        closed = list(pts)
        if closed[0] != closed[-1]:
            closed.append(closed[0])
        final_pts = _simplify_lasso(closed) if smooth else closed
        if len(final_pts) < 4:
            return False

        self.push_snapshot()
        center, radius = _region_center_and_radius(final_pts)
        rid            = _next_region_id(self.layers)
        self.layers[layer_idx].regions.append(
            FilledRegion(exterior=final_pts, holes=[], region_id=rid, center=center, radius=radius)
        )
        return True

    def add_outline_stroke(
        self, layer_idx: int, pts: List[Point2D], closed: bool = False
    ) -> bool:
        if not (0 <= layer_idx < len(self.layers)) or len(pts) < 2:
            return False
        self.push_snapshot()
        final_pts = list(pts)
        if closed and final_pts[0] != final_pts[-1]:
            final_pts.append(final_pts[0])
        self.layers[layer_idx].outlines.append(
            Polyline(points=final_pts, is_hatch=False, is_closed=closed)
        )
        return True

    def add_shape(
        self, layer_idx: int, kind: str, p0: Point2D, p1: Point2D, as_region: bool = True
    ) -> bool:
        pts = _shape_points(kind, p0, p1)
        if len(pts) < 4: return False
        if as_region:
            return self.add_polygon_region(layer_idx, pts, smooth=False)
        return self.add_outline_stroke(layer_idx, pts, closed=True)

    def erase_at(
        self, pt: Point2D, radius: float, active_layer_idx: Optional[int] = None, snapshot: bool = True
    ) -> bool:
        eraser  = Point(pt[0], pt[1]).buffer(max(0.5, float(radius)))
        targets = (
            [self.layers[active_layer_idx]]
            if (active_layer_idx is not None and 0 <= active_layer_idx < len(self.layers))
            else [l for l in self.layers if l.enabled]
        )
        # Check if anything intersects before pushing a snapshot.
        hit_any = False
        for lyr in targets:
            if _layer_hits_eraser(lyr, eraser):
                hit_any = True
                break
        if not hit_any: return False
        if snapshot: self.push_snapshot()
        for lyr in targets:
            _erase_from_layer(lyr, eraser)
        return True


def _layer_hits_eraser(lyr: ColourLayer, eraser_geom) -> bool:
    eb = eraser_geom.bounds
    for poly in lyr.outlines:
        if len(poly.points) >= 2 and _aabb_overlaps(_get_poly_aabb(poly), eb) and LineString(poly.points).intersects(eraser_geom):
            return True
    for reg in lyr.regions:
        if len(reg.exterior) < 3 or not _aabb_overlaps(_get_reg_aabb(reg), eb):
            continue
        pg = Polygon(reg.exterior, [h for h in reg.holes if len(h) >= 3])
        if not pg.is_valid: pg = pg.buffer(0)
        if not pg.is_empty and pg.intersects(eraser_geom):
            return True
    return False
