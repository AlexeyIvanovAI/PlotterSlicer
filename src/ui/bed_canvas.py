# @author Alexey Ivanov
"""Interactive 2D bed canvas supporting multi-object selection, dragging, scaling, and CBN clicks."""

import math
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene, QGraphicsView
from shapely.geometry import Point, Polygon

from src.core.settings import ColourLayer, PlotJob, PlotterSettings, Point2D


class BedCanvas(QGraphicsView):
    """Zoomable, pannable 2D bed canvas supporting Prepare layout editing and Sliced preview."""

    object_selected     = Signal(int)
    region_clicked      = Signal(int, int)
    region_context_menu = Signal(int, int, int, QPoint)
    artwork_moved       = Signal(int, float, float)
    artwork_scaled      = Signal(int, float, float, float)
    boundary_changed    = Signal(float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._scene.setItemIndexMethod(QGraphicsScene.NoIndex)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setOptimizationFlag(QGraphicsView.DontSavePainterState, True)
        self.setOptimizationFlag(QGraphicsView.DontAdjustForAntialiasing, True)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setBackgroundBrush(QBrush(QColor("#1B1E24")))

        self._show_travel    = False
        self._show_hatches   = True
        self._prepare_mode   = True
        self._total_segments = 0
        self._aa_timer       = QTimer(self)
        self._aa_timer.setSingleShot(True)
        self._aa_timer.setInterval(150)
        self._aa_timer.timeout.connect(self._restore_antialiasing)
        self._last_job:      Optional[PlotJob]         = None
        self._last_settings: Optional[PlotterSettings] = None

        self._obj_bounds:      Dict[int, Tuple[float, float, float, float]] = {}
        self._obj_locked:      Dict[int, bool]                              = {}
        self._selected_obj_id: Optional[int]                                = None
        self._cbn_hits:        List[Tuple[int, int, Polygon]]               = []
        self._region_hits:     List[Tuple[int, int, int, Polygon]]          = []

        self._press_pos:      Optional[QPoint]                 = None
        self._drag_mode:      Optional[str]                    = None
        self._drag_obj_id:    Optional[int]                    = None
        self._drag_moved:     bool                             = False
        self._drag_start_bed: Point2D                          = (0.0, 0.0)
        self._drag_anchor:    Point2D                          = (0.0, 0.0)
        self._orig_art_rect:  Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._orig_bnd_rect:  Tuple[float, float, float, float] = (25.0, 25.0, 150.0, 150.0)

    def _restore_antialiasing(self) -> None:
        self.setRenderHint(QPainter.Antialiasing, self._total_segments <= 15000)

    def set_prepare_mode(self, prepare: bool) -> None:
        self._prepare_mode = prepare
        if self._last_settings is not None:
            self.render_job(self._last_job, self._last_settings, fit=False)

    def set_plate_objects(
        self,
        obj_bounds: Dict[int, Tuple[float, float, float, float]],
        selected_id: Optional[int],
        obj_locked: Dict[int, bool],
    ) -> None:
        self._obj_bounds      = dict(obj_bounds)
        self._selected_obj_id = selected_id
        self._obj_locked      = dict(obj_locked)

    def set_region_hit_polys(self, hit_polys: List[Tuple[int, int, int, List[Point2D], List[List[Point2D]]]]) -> None:
        hits: List[Tuple[int, int, int, Polygon]] = []
        for oid, lyr_idx, rid, ext, holes in hit_polys:
            if len(ext) < 3: continue
            valid_holes = [h for h in holes if len(h) >= 3]
            poly        = Polygon(ext, valid_holes)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not poly.is_empty:
                hits.append((oid, lyr_idx, rid, poly))
        self._region_hits = hits

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if not self._prepare_mode or not self._region_hits or self._last_settings is None:
            return
        bx, by  = self._to_bed(event.pos())
        pt      = Point(bx, by)
        matches = [(poly.area, oid, lyr_idx, rid) for oid, lyr_idx, rid, poly in self._region_hits if poly.contains(pt)]
        if not matches:
            return
        matches.sort(key=lambda item: item[0])
        _area, oid, lyr_idx, rid = matches[0]
        self.region_context_menu.emit(oid, lyr_idx, rid, event.globalPos())
        event.accept()

    def set_cbn_hit_polys(self, hit_polys: List[Tuple[int, int, List[Point2D], List[List[Point2D]]]]) -> None:
        hits: List[Tuple[int, int, Polygon]] = []
        for oid, rid, ext, holes in hit_polys:
            if len(ext) < 3: continue
            valid_holes = [h for h in holes if len(h) >= 3]
            poly        = Polygon(ext, valid_holes)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not poly.is_empty:
                hits.append((oid, rid, poly))
        self._cbn_hits = hits

    def _to_bed(self, pos: QPoint) -> Point2D:
        scene_pt = self.mapToScene(pos)
        bh       = self._last_settings.bed_height_mm if self._last_settings else 200.0
        return (float(scene_pt.x()), float(bh - scene_pt.y()))

    @staticmethod
    def _corner_hit(pt: Point2D, rect: Tuple[float, float, float, float], tol: float = 4.5) -> Optional[Point2D]:
        x0, y0, x1, y1 = rect
        corners = [((x0, y0), (x1, y1)), ((x1, y0), (x0, y1)), ((x0, y1), (x1, y0)), ((x1, y1), (x0, y0))]
        for c, opp in corners:
            if math.hypot(pt[0] - c[0], pt[1] - c[1]) <= tol:
                return opp
        return None

    @staticmethod
    def _point_in_rect(pt: Point2D, rect: Tuple[float, float, float, float]) -> bool:
        return rect[0] <= pt[0] <= rect[2] and rect[1] <= pt[1] <= rect[3]

    @staticmethod
    def _near_rect_border(pt: Point2D, rect: Tuple[float, float, float, float], tol: float = 4.0) -> bool:
        in_outer = (rect[0] - tol) <= pt[0] <= (rect[2] + tol) and (rect[1] - tol) <= pt[1] <= (rect[3] + tol)
        in_inner = (rect[0] + tol) <= pt[0] <= (rect[2] - tol) and (rect[1] + tol) <= pt[1] <= (rect[3] - tol)
        return in_outer and not in_inner

    def _hit_any_object(self, pt: Point2D) -> Optional[int]:
        matches = []
        for oid, r in self._obj_bounds.items():
            if self._point_in_rect(pt, r):
                area = max(1.0, (r[2] - r[0]) * (r[3] - r[1]))
                matches.append((0 if oid == self._selected_obj_id else 1, area, oid))
        if not matches: return None
        matches.sort()
        return matches[0][2]

    def _pick_drag_mode(self, pt: Point2D, s: PlotterSettings) -> Optional[str]:
        bx, by, bw, bh = s.boundary_rect()
        bnd_rect       = (bx, by, bx + bw, by + bh)

        sel_id   = self._selected_obj_id
        sel_rect = self._obj_bounds.get(sel_id) if sel_id is not None else None
        sel_lock = self._obj_locked.get(sel_id, False) if sel_id is not None else False

        if sel_rect is not None and not sel_lock:
            opp = self._corner_hit(pt, sel_rect)
            if opp is not None:
                self._drag_obj_id   = sel_id
                self._drag_anchor   = opp
                self._orig_art_rect = sel_rect
                return "scale_art"

        if not s.lock_boundary:
            opp = self._corner_hit(pt, bnd_rect)
            if opp is not None:
                self._drag_anchor   = opp
                self._orig_bnd_rect = (bx, by, bw, bh)
                return "resize_bound"

        hit_oid = self._hit_any_object(pt)
        if hit_oid is not None:
            if hit_oid != self._selected_obj_id:
                self._selected_obj_id = hit_oid
                self.object_selected.emit(hit_oid)
            if not self._obj_locked.get(hit_oid, False):
                self._drag_obj_id   = hit_oid
                self._orig_art_rect = self._obj_bounds[hit_oid]
                return "move_art"
            return None

        if not s.lock_boundary and self._near_rect_border(pt, bnd_rect):
            self._orig_bnd_rect = (bx, by, bw, bh)
            return "move_bound"

        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._last_settings is not None:
            self._press_pos  = event.pos()
            self._drag_moved = False
            if self._prepare_mode:
                pt   = self._to_bed(event.pos())
                mode = self._pick_drag_mode(pt, self._last_settings)
                if mode is not None:
                    self._drag_mode      = mode
                    self._drag_start_bed = pt
                    event.accept()
                    return
        self._drag_mode = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None or self._press_pos is None or self._last_settings is None:
            super().mouseMoveEvent(event)
            return
        if not self._drag_moved and (event.pos() - self._press_pos).manhattanLength() <= 4:
            return
        self._drag_moved = True
        self._apply_drag(self._to_bed(event.pos()))
        event.accept()

    def _scale_art_drag(self, pt: Point2D) -> None:
        if self._drag_obj_id is None: return
        ax, ay             = self._drag_anchor
        ox0, oy0, ox1, oy1 = self._orig_art_rect
        old_diag           = max(1.0, math.hypot(ox1 - ox0, oy1 - oy0))
        new_diag           = max(4.0, math.hypot(pt[0] - ax, pt[1] - ay))
        factor             = max(0.1, min(10.0, new_diag / old_diag))
        old_cx             = (ox0 + ox1) / 2.0
        old_cy             = (oy0 + oy1) / 2.0
        new_cx             = ax + (old_cx - ax) * factor
        new_cy             = ay + (old_cy - ay) * factor
        hw                 = (ox1 - ox0) * factor / 2.0
        hh                 = (oy1 - oy0) * factor / 2.0
        self._orig_art_rect = (new_cx - hw, new_cy - hh, new_cx + hw, new_cy + hh)
        self.artwork_scaled.emit(self._drag_obj_id, factor, new_cx, new_cy)

    def _apply_drag(self, pt: Point2D) -> None:
        s = self._last_settings
        if s is None: return
        dx = pt[0] - self._drag_start_bed[0]
        dy = pt[1] - self._drag_start_bed[1]

        if self._drag_mode == "move_art" and self._drag_obj_id is not None:
            self._drag_start_bed = pt
            self.artwork_moved.emit(self._drag_obj_id, dx, dy)
            return
        if self._drag_mode == "scale_art":
            self._scale_art_drag(pt)
            return
        if self._drag_mode == "move_bound":
            bx, by, bw, bh = self._orig_bnd_rect
            nx = max(0.0, min(s.bed_width_mm - bw, bx + dx))
            ny = max(0.0, min(s.bed_height_mm - bh, by + dy))
            self.boundary_changed.emit(nx, ny, bw, bh)
            return
        if self._drag_mode == "resize_bound":
            ax, ay = self._drag_anchor
            cx     = max(0.0, min(s.bed_width_mm, pt[0]))
            cy     = max(0.0, min(s.bed_height_mm, pt[1]))
            self.boundary_changed.emit(min(ax, cx), min(ay, cy), max(10.0, abs(cx - ax)), max(10.0, abs(cy - ay)))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        was_drag = self._drag_mode is not None
        moved    = self._drag_moved
        self._drag_mode   = None
        self._drag_obj_id = None
        self._drag_moved  = False
        if not was_drag:
            super().mouseReleaseEvent(event)
        else:
            event.accept()

        if moved or event.button() != Qt.LeftButton or self._press_pos is None:
            return
        if (event.pos() - self._press_pos).manhattanLength() > 4:
            return
        if not self._cbn_hits or self._last_settings is None:
            return

        bx, by  = self._to_bed(event.pos())
        pt      = Point(bx, by)
        matches = [(poly.area, oid, rid) for oid, rid, poly in self._cbn_hits if poly.contains(pt)]
        if matches:
            matches.sort(key=lambda item: item[0])
            self.region_clicked.emit(matches[0][1], matches[0][2])

    def set_show_travel(self, show: bool) -> None:
        self._show_travel = show
        if self._last_settings is not None:
            self.render_job(self._last_job, self._last_settings, fit=False)

    def set_show_hatches(self, show: bool) -> None:
        self._show_hatches = show
        if self._last_settings is not None:
            self.render_job(self._last_job, self._last_settings, fit=False)

    def wheelEvent(self, event: QWheelEvent) -> None:
        self.setRenderHint(QPainter.Antialiasing, False)
        self._aa_timer.start()
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def fit_bed(self, settings: Optional[PlotterSettings] = None) -> None:
        s = settings or self._last_settings
        if s is None: return
        rect = QRectF(-12.0, -12.0, s.bed_width_mm + 24.0, s.bed_height_mm + 24.0)
        self.fitInView(rect, Qt.KeepAspectRatio)

    def _to_scene(self, x_mm: float, y_mm: float, bed_h: float) -> QPointF:
        return QPointF(x_mm, bed_h - y_mm)

    def _draw_corner_handles(self, rect: Tuple[float, float, float, float], bed_h: float, color_hex: str) -> None:
        x0, y0, x1, y1 = rect
        hr    = 2.0
        pen   = QPen(QColor("#111111"), 0.35)
        brush = QBrush(QColor(color_hex))
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            sp = self._to_scene(cx, cy, bed_h)
            self._scene.addRect(QRectF(sp.x() - hr, sp.y() - hr, hr * 2.0, hr * 2.0), pen, brush)

    def _draw_bed_grid(self, bw: float, bh: float) -> None:
        bed_pen = QPen(QColor("#5C6773"), 0.8)
        bed_pen.setCosmetic(False)
        self._scene.addRect(QRectF(0.0, 0.0, bw, bh), bed_pen, QBrush(QColor("#F7F7F4")))

        minor_path = QPainterPath()
        major_path = QPainterPath()
        x = 10.0
        while x < bw:
            dst = major_path if int(round(x)) % 50 == 0 else minor_path
            dst.moveTo(x, 0.0)
            dst.lineTo(x, bh)
            x += 10.0
        y = 10.0
        while y < bh:
            dst = major_path if int(round(y)) % 50 == 0 else minor_path
            dst.moveTo(0.0, y)
            dst.lineTo(bw, y)
            y += 10.0

        self._scene.addPath(minor_path, QPen(QColor("#E2E5EA"), 0.3))
        self._scene.addPath(major_path, QPen(QColor("#C8CDD6"), 0.5))
        self._scene.addLine(0.0, bh, 15.0, bh, QPen(QColor("#D94A4A"), 1.0))
        self._scene.addLine(0.0, bh, 0.0, bh - 15.0, QPen(QColor("#3CA35B"), 1.0))

    def _draw_object_boxes(self, bh: float) -> None:
        for oid, rect in self._obj_bounds.items():
            ax0, ay0, ax1, ay1 = rect
            is_sel = oid == self._selected_obj_id
            col    = "#E67E22" if is_sel else "#94A3B8"
            width  = 0.7 if is_sel else 0.4
            self._scene.addRect(QRectF(ax0, bh - ay1, ax1 - ax0, ay1 - ay0), QPen(QColor(col), width, Qt.DashLine))
            if is_sel and not self._obj_locked.get(oid, False):
                self._draw_corner_handles(rect, bh, "#E67E22")

    def _prepare_fill_color(self, layer: ColourLayer, qcolor: QColor, auto_bw: bool) -> QColor:
        """Compute semi-transparent Prepare-mode fill tint (colour or grayscale darkness)."""
        is_bw = auto_bw or layer.hex_color.lower() == "#111111"
        if is_bw:
            lum = layer.effective_luminance()
            if not layer.shading_enabled or lum >= 0.85:
                return QColor(240, 240, 240, 25)
            shade = int(round(max(12.0, min(215.0, lum * 220.0))))
            alpha = int(round(165.0 - lum * 115.0))
            return QColor(shade, shade, shade, max(45, min(175, alpha)))

        fill = QColor(qcolor)
        fill.setAlpha(115 if layer.shading_enabled else 35)
        return fill

    def _draw_prepare_regions(
        self, layer: ColourLayer, bh: float, qcolor: QColor, auto_bw: bool, cache_heavy: bool
    ) -> None:
        if not layer.regions:
            return
        combined = QPainterPath()
        combined.setFillRule(Qt.OddEvenFill)

        for reg in layer.regions:
            if len(reg.exterior) < 3: continue
            combined.addPolygon(QPolygonF([QPointF(px, bh - py) for px, py in reg.exterior]))
            for hole in reg.holes:
                if len(hole) >= 3:
                    combined.addPolygon(QPolygonF([QPointF(px, bh - py) for px, py in hole]))

        if combined.isEmpty():
            return
        item = self._scene.addPath(combined, QPen(Qt.NoPen), QBrush(self._prepare_fill_color(layer, qcolor, auto_bw)))
        if cache_heavy:
            item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)

    @staticmethod
    def _append_polys_to_path(
        polys, bh: float, dst_path: QPainterPath, travel_path: Optional[QPainterPath], prev_pt: Optional[QPointF]
    ) -> Optional[QPointF]:
        for poly in polys:
            if len(poly.points) < 2: continue
            x0, y0 = poly.points[0]
            first  = QPointF(x0, bh - y0)
            if travel_path is not None and prev_pt is not None:
                travel_path.moveTo(prev_pt)
                travel_path.lineTo(first)
            dst_path.moveTo(first)
            for px, py in poly.points[1:]:
                dst_path.lineTo(px, bh - py)
            lx, ly  = poly.points[-1]
            prev_pt = QPointF(lx, bh - ly)
        return prev_pt

    def _draw_layer_polylines(
        self,
        layer: ColourLayer,
        bh: float,
        qcolor: QColor,
        travel_path: Optional[QPainterPath],
        prev_pt: Optional[QPointF],
        cache_heavy: bool,
    ) -> Optional[QPointF]:
        if layer.outlines:
            out_path = QPainterPath()
            prev_pt  = self._append_polys_to_path(layer.outlines, bh, out_path, travel_path, prev_pt)
            if not out_path.isEmpty():
                item = self._scene.addPath(out_path, QPen(qcolor, 0.55, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                if cache_heavy: item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)

        if self._show_hatches and layer.hatches:
            hatch_path = QPainterPath()
            prev_pt    = self._append_polys_to_path(layer.hatches, bh, hatch_path, travel_path, prev_pt)
            if not hatch_path.isEmpty():
                item = self._scene.addPath(hatch_path, QPen(qcolor, 0.38, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                if cache_heavy: item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)

        return prev_pt

    def render_job(
        self, job: Optional[PlotJob], settings: PlotterSettings, fit: bool = False
    ) -> None:
        self._last_job      = job
        self._last_settings = settings
        self._scene.clear()

        bw, bh = settings.bed_width_mm, settings.bed_height_mm
        self._draw_bed_grid(bw, bh)

        bx, by, p_w, p_h = settings.boundary_rect()
        show_boundary    = self._prepare_mode or settings.enable_skirt
        self._boundary_visible_in_scene = show_boundary
        if show_boundary:
            pen = QPen(QColor("#4FA3D1"), 0.65, Qt.DashLine) if self._prepare_mode else QPen(QColor("#E69F00"), 0.6, Qt.SolidLine)
            self._scene.addRect(QRectF(bx, bh - (by + p_h), p_w, p_h), pen)
            if self._prepare_mode and not settings.lock_boundary:
                self._draw_corner_handles((bx, by, bx + p_w, by + p_h), bh, "#4FA3D1")

        if job is None:
            self._total_segments = 0
            self.setRenderHint(QPainter.Antialiasing, True)
            if fit: self.fit_bed(settings)
            return

        total_segs = sum(
            max(0, len(p.points) - 1)
            for lyr in job.layers if lyr.enabled
            for p in (lyr.outlines + (lyr.hatches if self._show_hatches else []))
        )
        self._total_segments = total_segs
        self.setRenderHint(QPainter.Antialiasing, total_segs <= 15000)
        cache_heavy = total_segs > 2000

        if self._prepare_mode:
            for layer in job.layers:
                if not layer.enabled: continue
                qcolor = QColor(layer.hex_color)
                if not qcolor.isValid(): qcolor = QColor("#111111")
                self._draw_prepare_regions(layer, bh, qcolor, settings.auto_bw_mode, cache_heavy)

        travel_path = QPainterPath() if self._show_travel else None
        prev_pt: Optional[QPointF] = None
        for layer in job.layers:
            if not layer.enabled: continue
            qcolor = QColor(layer.hex_color)
            if not qcolor.isValid(): qcolor = QColor("#111111")
            prev_pt = self._draw_layer_polylines(layer, bh, qcolor, travel_path, prev_pt, cache_heavy)

        if travel_path is not None and not travel_path.isEmpty():
            t_item = self._scene.addPath(travel_path, QPen(QColor(80, 175, 220, 120), 0.35, Qt.DashLine))
            if cache_heavy: t_item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)

        if self._prepare_mode and not job.source_path.startswith("calibration:"):
            self._draw_object_boxes(bh)

        if job.annotations:
            font = self.font()
            font.setPointSizeF(3.5)
            font.setBold(True)
            for ax, ay, text in job.annotations:
                item = self._scene.addSimpleText(text, font)
                item.setBrush(QBrush(QColor("#1F2937")))
                pt = self._to_scene(ax, ay, bh)
                item.setPos(pt.x(), pt.y() - 3.5)

        if fit: self.fit_bed(settings)
