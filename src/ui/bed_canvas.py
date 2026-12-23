# @author Alexey Ivanov
"""Interactive 2D bed preview canvas with grid, colour layers, hatches, travel moves, zoom/pan."""

from typing import List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView
from shapely.geometry import Point, Polygon

from src.core.settings import PlotJob, PlotterSettings, Point2D


class BedCanvas(QGraphicsView):
    """Zoomable, pannable 2D preview of the plotter bed and sliced paths."""

    region_clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setBackgroundBrush(QBrush(QColor("#1B1E24")))

        self._show_travel   = False
        self._show_hatches  = True
        self._last_job:      Optional[PlotJob]         = None
        self._last_settings: Optional[PlotterSettings] = None
        self._cbn_hits:      List[Tuple[int, int, Polygon]] = []
        self._press_pos:     Optional[QPoint]          = None

    def set_cbn_hit_polys(self, hit_polys: List[Tuple[int, int, List[Point2D]]]) -> None:
        self._cbn_hits = [
            (rid, cidx, Polygon(pts))
            for rid, cidx, pts in hit_polys
            if len(pts) >= 3
        ]

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = event.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if event.button() != Qt.LeftButton or self._press_pos is None:
            return
        if (event.pos() - self._press_pos).manhattanLength() > 4:
            return
        if not self._cbn_hits or self._last_settings is None:
            return

        scene_pt = self.mapToScene(event.pos())
        bx       = float(scene_pt.x())
        by       = float(self._last_settings.bed_height_mm - scene_pt.y())
        pt       = Point(bx, by)

        # Pick smallest containing polygon so inner islands win over outer backdrops.
        matches = [(poly.area, rid) for rid, _cidx, poly in self._cbn_hits if poly.contains(pt)]
        if matches:
            matches.sort(key=lambda item: item[0])
            self.region_clicked.emit(matches[0][1])

    def set_show_travel(self, show: bool) -> None:
        self._show_travel = show
        if self._last_settings is not None:
            self.render_job(self._last_job, self._last_settings, fit=False)

    def set_show_hatches(self, show: bool) -> None:
        self._show_hatches = show
        if self._last_settings is not None:
            self.render_job(self._last_job, self._last_settings, fit=False)

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def fit_bed(self, settings: Optional[PlotterSettings] = None) -> None:
        s = settings or self._last_settings
        if s is None:
            return
        rect = QRectF(-12.0, -12.0, s.bed_width_mm + 24.0, s.bed_height_mm + 24.0)
        self.fitInView(rect, Qt.KeepAspectRatio)

    def _to_scene(self, x_mm: float, y_mm: float, bed_h: float) -> QPointF:
        # Printer origin (0, 0) is bottom-left; Qt scene Y grows downward.
        return QPointF(x_mm, bed_h - y_mm)

    def render_job(
        self,
        job: Optional[PlotJob],
        settings: PlotterSettings,
        fit: bool = False,
    ) -> None:
        self._last_job = job
        self._last_settings = settings
        self._scene.clear()

        bw = settings.bed_width_mm
        bh = settings.bed_height_mm

        # Bed plate background
        bed_pen = QPen(QColor("#5C6773"), 0.8)
        bed_pen.setCosmetic(False)
        self._scene.addRect(
            QRectF(0.0, 0.0, bw, bh),
            bed_pen,
            QBrush(QColor("#F7F7F4")),
        )

        # 10mm minor grid and 50mm major grid
        minor_pen = QPen(QColor("#E2E5EA"), 0.3)
        major_pen = QPen(QColor("#C8CDD6"), 0.5)

        x = 10.0
        while x < bw:
            pen = major_pen if int(round(x)) % 50 == 0 else minor_pen
            self._scene.addLine(x, 0.0, x, bh, pen)
            x += 10.0

        y = 10.0
        while y < bh:
            pen = major_pen if int(round(y)) % 50 == 0 else minor_pen
            self._scene.addLine(0.0, y, bw, y, pen)
            y += 10.0

        # Printable area guide box
        pw = settings.print_width_mm
        ph = settings.print_height_mm
        px0 = (bw - pw) / 2.0
        py0 = (bh - ph) / 2.0
        guide_pen = QPen(QColor("#4FA3D1"), 0.5, Qt.DashLine)
        self._scene.addRect(QRectF(px0, py0, pw, ph), guide_pen)

        # Origin axes indicator at bottom-left (0, 0)
        self._scene.addLine(0.0, bh, 15.0, bh, QPen(QColor("#D94A4A"), 1.0))
        self._scene.addLine(0.0, bh, 0.0, bh - 15.0, QPen(QColor("#3CA35B"), 1.0))

        if job is None:
            if fit:
                self.fit_bed(settings)
            return

        # Optional skirt boundary preview
        if settings.enable_skirt and job.bed_bounds is not None:
            min_x, min_y, max_x, max_y = job.bed_bounds
            m = settings.skirt_margin_mm
            sx0 = max(0.0, min_x - m)
            sy0 = max(0.0, min_y - m)
            sx1 = min(bw, max_x + m)
            sy1 = min(bh, max_y + m)
            skirt_pen = QPen(QColor("#E69F00"), 0.5, Qt.DotLine)
            self._scene.addRect(
                QRectF(sx0, bh - sy1, sx1 - sx0, sy1 - sy0), skirt_pen
            )

        # Draw enabled layers and optional travel moves
        travel_pen = QPen(QColor(80, 175, 220, 120), 0.35, Qt.DashLine)
        prev_pt: Optional[QPointF] = None

        for layer in job.layers:
            if not layer.enabled:
                continue
            qcolor = QColor(layer.hex_color)
            if not qcolor.isValid():
                qcolor = QColor("#111111")

            outline_pen = QPen(qcolor, 0.55, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            hatch_pen = QPen(qcolor, 0.38, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

            polys = list(layer.outlines)
            if self._show_hatches:
                polys.extend(layer.hatches)

            for poly in polys:
                if len(poly.points) < 2:
                    continue
                first = self._to_scene(poly.points[0][0], poly.points[0][1], bh)
                if self._show_travel and prev_pt is not None:
                    self._scene.addLine(
                        prev_pt.x(), prev_pt.y(), first.x(), first.y(), travel_pen
                    )

                path = QPainterPath(first)
                for px, py in poly.points[1:]:
                    path.lineTo(self._to_scene(px, py, bh))
                self._scene.addPath(path, hatch_pen if poly.is_hatch else outline_pen)
                last_x, last_y = poly.points[-1]
                prev_pt = self._to_scene(last_x, last_y, bh)

        # Optional canvas text annotations (e.g. Z-step labels, hatch spacing labels)
        if job.annotations:
            font = self.font()
            font.setPointSizeF(3.5)
            font.setBold(True)
            for ax, ay, text in job.annotations:
                item = self._scene.addSimpleText(text, font)
                item.setBrush(QBrush(QColor("#1F2937")))
                pt = self._to_scene(ax, ay, bh)
                item.setPos(pt.x(), pt.y() - 3.5)

        if fit:
            self.fit_bed(settings)
