# @author Alexey Ivanov
"""Interactive 2D bed canvas supporting multi-object selection, dragging, scaling, and CBN clicks."""

import math
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QGraphicsScene, QGraphicsView, QWidget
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
        self._total_segments  = 0
        self._gl_enabled      = False
        self._desired_opengl  = False
        self._plotting_active = False
        self._cached_pixmap: Optional[QPixmap] = None
        self._pixmap_key:    Optional[tuple]   = None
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
        self._orig_bnd_rect:   Tuple[float, float, float, float] = (25.0, 25.0, 150.0, 150.0)
        self._untraced_previews: list                            = []

    def set_untraced_previews(self, previews: list) -> None:
        self._untraced_previews = list(previews)
        self._pixmap_key = None

    def set_plotting_active(self, active: bool) -> None:
        """Use software viewport while plotting to avoid GL context-loss crashes."""
        active = bool(active)
        if active == self._plotting_active:
            return
        self._plotting_active = active
        if active:
            if self._gl_enabled:
                self.setViewport(QWidget())
                self._gl_enabled = False
            return
        self.set_opengl_enabled(self._desired_opengl)

    def set_opengl_enabled(self, enabled: bool) -> None:
        """Enable optional QOpenGLWidget GPU viewport with safe software fallback."""
        self._desired_opengl = bool(enabled)
        target = self._desired_opengl and not self._plotting_active
        if target == self._gl_enabled:
            return
        if not target:
            self.setViewport(QWidget())
            self._gl_enabled = False
            return
        if QApplication.platformName() in ("offscreen", "minimal"):
            return
        try:
            from PySide6.QtGui import QSurfaceFormat
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            fmt = QSurfaceFormat()
            fmt.setSamples(4)
            gl_w = QOpenGLWidget()
            gl_w.setFormat(fmt)
            self.setViewport(gl_w)
            self._gl_enabled = True
        except Exception:
            self.setViewport(QWidget())
            self._gl_enabled = False

    def clear_cache(self) -> None:
        """Drop cached QPixmap and scene references to prevent memory leaks."""
        self._cached_pixmap = None
        self._pixmap_key    = None
        self._last_job      = None
        self._region_hits   = []
        self._cbn_hits      = []
        self._scene.clear()

    def _restore_antialiasing(self) -> None:
        self.setRenderHint(QPainter.Antialiasing, True)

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

    def _paint_bed_grid(self, painter: QPainter, bw: float, bh: float) -> None:
        painter.fillRect(QRectF(0.0, 0.0, bw, bh), QColor("#F7F7F4"))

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

        painter.setPen(QPen(QColor("#E2E5EA"), 0.3))
        painter.drawPath(minor_path)
        painter.setPen(QPen(QColor("#C8CDD6"), 0.5))
        painter.drawPath(major_path)
        painter.setPen(QPen(QColor("#5C6773"), 0.8))
        painter.drawRect(QRectF(0.0, 0.0, bw, bh))
        painter.setPen(QPen(QColor("#D94A4A"), 1.0))
        painter.drawLine(QPointF(0.0, bh), QPointF(15.0, bh))
        painter.setPen(QPen(QColor("#3CA35B"), 1.0))
        painter.drawLine(QPointF(0.0, bh), QPointF(0.0, bh - 15.0))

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

    def _paint_prepare_regions(
        self, painter: QPainter, layer: ColourLayer, bh: float, qcolor: QColor, auto_bw: bool
    ) -> None:
        if not layer.regions:
            return
        brush = QBrush(self._prepare_fill_color(layer, qcolor, auto_bw))
        painter.setPen(Qt.NoPen)
        painter.setBrush(brush)

        for reg in layer.regions:
            if len(reg.exterior) < 3: continue
            ext_poly = QPolygonF([QPointF(px, bh - py) for px, py in reg.exterior])
            if not reg.holes:
                painter.drawPolygon(ext_poly)
                continue
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            path.addPolygon(ext_poly)
            for hole in reg.holes:
                if len(hole) >= 3:
                    path.addPolygon(QPolygonF([QPointF(px, bh - py) for px, py in hole]))
            painter.fillPath(path, brush)

    @staticmethod
    def _paint_polys(
        painter: QPainter,
        polys,
        bh: float,
        pen: QPen,
        travel_lines: Optional[List[Tuple[QPointF, QPointF]]],
        prev_pt: Optional[QPointF],
    ) -> Optional[QPointF]:
        painter.setPen(pen)
        for poly in polys:
            if len(poly.points) < 2: continue
            pts   = [QPointF(px, bh - py) for px, py in poly.points]
            first = pts[0]
            if travel_lines is not None and prev_pt is not None:
                travel_lines.append((prev_pt, first))
            painter.drawPolyline(QPolygonF(pts))
            prev_pt = pts[-1]
        return prev_pt

    def _paint_layer_polylines(
        self,
        painter: QPainter,
        layer: ColourLayer,
        bh: float,
        qcolor: QColor,
        travel_lines: Optional[List[Tuple[QPointF, QPointF]]],
        prev_pt: Optional[QPointF],
        pen_width_mm: float = 0.45,
    ) -> Optional[QPointF]:
        if layer.outlines:
            pen     = QPen(qcolor, pen_width_mm, Qt.SolidLine, Qt.FlatCap, Qt.BevelJoin)
            prev_pt = self._paint_polys(painter, layer.outlines, bh, pen, travel_lines, prev_pt)
        if self._show_hatches and layer.hatches:
            pen     = QPen(qcolor, max(0.20, pen_width_mm * 0.85), Qt.SolidLine, Qt.FlatCap, Qt.BevelJoin)
            prev_pt = self._paint_polys(painter, layer.hatches, bh, pen, travel_lines, prev_pt)
        return prev_pt

    def _paint_job_to_painter(
        self, painter: QPainter, job: PlotJob, settings: PlotterSettings, bh: float
    ) -> None:
        if self._prepare_mode:
            for layer in job.layers:
                if not layer.enabled: continue
                qcolor = QColor(layer.hex_color)
                if not qcolor.isValid(): qcolor = QColor("#111111")
                self._paint_prepare_regions(painter, layer, bh, qcolor, settings.auto_bw_mode)

        pen_w = max(0.20, float(settings.pen_tip_mm))
        travel_lines: Optional[List[Tuple[QPointF, QPointF]]] = [] if self._show_travel else None
        prev_pt: Optional[QPointF] = None
        for layer in job.layers:
            if not layer.enabled: continue
            qcolor = QColor(layer.hex_color)
            if not qcolor.isValid(): qcolor = QColor("#111111")
            prev_pt = self._paint_layer_polylines(painter, layer, bh, qcolor, travel_lines, prev_pt, pen_w)

        if travel_lines:
            painter.setPen(QPen(QColor(80, 175, 220, 120), 0.35, Qt.DashLine))
            for p0, p1 in travel_lines:
                painter.drawLine(p0, p1)

    def _build_static_pixmap(self, job: Optional[PlotJob], settings: PlotterSettings) -> QPixmap:
        """Rasterize bed grid + vector layers once into a crisp 1600px offscreen QPixmap."""
        bw, bh  = settings.bed_width_mm, settings.bed_height_mm
        max_dim = 1600.0
        scale   = max_dim / max(1.0, max(bw, bh))
        pw      = max(64, int(round(bw * scale)))
        ph      = max(64, int(round(bh * scale)))

        pix = QPixmap(pw, ph)
        pix.fill(QColor("#F7F7F4"))
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.scale(scale, scale)
        self._paint_bed_grid(painter, bw, bh)
        if self._prepare_mode and self._untraced_previews:
            for (x0, y0, x1, y1), rgb in self._untraced_previews:
                h, w = rgb.shape[:2]
                qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format_RGB888)
                painter.drawImage(QRectF(x0, bh - y1, x1 - x0, y1 - y0), qimg)
        if job is not None:
            self._paint_job_to_painter(painter, job, settings, bh)
        painter.end()
        return pix

    def render_job(
        self, job: Optional[PlotJob], settings: PlotterSettings, fit: bool = False
    ) -> None:
        self._last_job      = job
        self._last_settings = settings
        self.set_opengl_enabled(bool(settings.use_opengl_viewport))
        self._scene.clear()

        bw, bh = settings.bed_width_mm, settings.bed_height_mm
        cache_key = (
            id(job), self._prepare_mode, self._show_hatches, self._show_travel,
            round(bw, 2), round(bh, 2), bool(settings.auto_bw_mode),
        )
        if self._cached_pixmap is None or self._pixmap_key != cache_key:
            self._cached_pixmap = self._build_static_pixmap(job, settings)
            self._pixmap_key    = cache_key

        pix_item = self._scene.addPixmap(self._cached_pixmap)
        pix_item.setTransformationMode(Qt.SmoothTransformation)
        sx = bw / float(max(1, self._cached_pixmap.width()))
        sy = bh / float(max(1, self._cached_pixmap.height()))
        pix_item.setTransform(QTransform.fromScale(sx, sy))

        bx, by, p_w, p_h = settings.boundary_rect()
        show_boundary    = self._prepare_mode or settings.enable_skirt
        self._boundary_visible_in_scene = show_boundary
        if show_boundary:
            pen = QPen(QColor("#4FA3D1"), 0.65, Qt.DashLine) if self._prepare_mode else QPen(QColor("#E69F00"), 0.6, Qt.SolidLine)
            self._scene.addRect(QRectF(bx, bh - (by + p_h), p_w, p_h), pen)
            if self._prepare_mode and not settings.lock_boundary:
                self._draw_corner_handles((bx, by, bx + p_w, by + p_h), bh, "#4FA3D1")

        if job is None:
            if fit: self.fit_bed(settings)
            return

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
