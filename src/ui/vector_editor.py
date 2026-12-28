# @author Alexey Ivanov
"""Dedicated Vector / SVG Editor dialog for editing raw ColourLayers directly with ghost overlay."""

import copy
from typing import List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.core.optimizer import compute_bounds
from src.core.settings import ColourLayer, Point2D
from src.vision.colour_by_number import describe_hex_color
from src.vision.vector_ops import VectorEditorState


def _swatch_icon(hex_color: str, size: int = 16) -> QIcon:
    pix = QPixmap(size, size)
    c   = QColor(hex_color)
    pix.fill(c if c.isValid() else QColor("#000000"))
    return QIcon(pix)


class VectorCanvas(QWidget):
    """Zoomable, pannable vector canvas with ghost image reference and vector drawing tools."""

    status_updated = Signal(str)
    layers_mutated = Signal()

    def __init__(self, layers: List[ColourLayer], ghost_rgb: Optional[np.ndarray] = None, parent=None):
        super().__init__(parent)
        self.state           = VectorEditorState(layers, max_history=25)
        self._ghost_rgb      = np.ascontiguousarray(ghost_rgb, dtype=np.uint8) if ghost_rgb is not None else None
        self.active_layer: int   = 0
        self.tool:         str   = "poly"
        self.as_region:    bool  = True
        self.dim_inactive: bool  = True
        self.erase_all:    bool  = False
        self.eraser_rad:   float = 12.0
        self.ref_opacity:  float = 0.25

        self._zoom:        float                 = 1.0
        self._pan:         QPointF               = QPointF(20.0, 20.0)
        self._space_down:  bool                  = False
        self._panning:     bool                  = False
        self._pan_origin:  QPoint                = QPoint(0, 0)
        self._pan_start:   QPointF               = QPointF(0.0, 0.0)
        self._drawing:     bool                  = False
        self._draft_pts:   List[Point2D]         = []
        self._drag_start:  Optional[Point2D]     = None
        self._drag_cur:    Optional[Point2D]     = None
        self._cursor_vec:  Optional[Point2D]     = None
        self._erase_snap:  bool                  = False
        self._cache_pix:   Optional[QPixmap]     = None
        self._cache_key:   Optional[tuple]       = None

        self.setMinimumSize(680, 500)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def invalidate_cache(self) -> None:
        self._cache_key = None

    def _content_bounds(self) -> Tuple[float, float, float, float]:
        if self._ghost_rgb is not None:
            h, w = self._ghost_rgb.shape[:2]
            return (0.0, 0.0, float(w), float(h))
        b = compute_bounds(self.state.layers)
        return b if b is not None else (0.0, 0.0, 400.0, 400.0)

    def fit_to_view(self) -> None:
        x0, y0, x1, y1 = self._content_bounds()
        vw = max(1.0, float(self.width()) - 32.0)
        vh = max(1.0, float(self.height()) - 32.0)
        cw = max(1.0, x1 - x0)
        ch = max(1.0, y1 - y0)
        self._zoom = min(vw / cw, vh / ch)
        self._pan  = QPointF(
            (self.width() - cw * self._zoom) / 2.0 - x0 * self._zoom,
            (self.height() - ch * self._zoom) / 2.0 - y0 * self._zoom,
        )
        self.update()

    def zoom_by(self, factor: float) -> None:
        cx, cy = self.width() / 2.0, self.height() / 2.0
        old_z  = self._zoom
        self._zoom = max(0.1, min(20.0, self._zoom * factor))
        ratio  = self._zoom / old_z
        self._pan = QPointF(cx - (cx - self._pan.x()) * ratio, cy - (cy - self._pan.y()) * ratio)
        self.update()

    def _to_vec(self, pos: QPoint) -> Point2D:
        return ((pos.x() - self._pan.x()) / self._zoom, (pos.y() - self._pan.y()) / self._zoom)

    def _to_scr(self, pt: Point2D) -> QPointF:
        return QPointF(self._pan.x() + pt[0] * self._zoom, self._pan.y() + pt[1] * self._zoom)

    def set_tool(self, tool: str) -> None:
        self.tool       = tool
        self._draft_pts = []
        self._drawing   = False
        self.update()

    def cancel_draft(self) -> None:
        self._draft_pts  = []
        self._drag_start = None
        self._drag_cur   = None
        self._drawing    = False
        self.update()

    def commit_draft(self) -> None:
        if self.tool == "poly" and len(self._draft_pts) >= 3:
            if self.state.add_polygon_region(self.active_layer, self._draft_pts, smooth=False):
                self.layers_mutated.emit()
        elif self.tool == "polyline" and len(self._draft_pts) >= 2:
            if self.state.add_outline_stroke(self.active_layer, self._draft_pts, closed=False):
                self.layers_mutated.emit()
        self._draft_pts = []
        self.update()

    def undo(self) -> None:
        if self.state.undo():
            self.invalidate_cache()
            self.cancel_draft()
            self.layers_mutated.emit()

    def redo(self) -> None:
        if self.state.redo():
            self.invalidate_cache()
            self.cancel_draft()
            self.layers_mutated.emit()

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        pos    = event.position()
        old_z  = self._zoom
        self._zoom = max(0.1, min(20.0, self._zoom * factor))
        ratio  = self._zoom / old_z
        self._pan = QPointF(pos.x() - (pos.x() - self._pan.x()) * ratio, pos.y() - (pos.y() - self._pan.y()) * ratio)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._space_down):
            self._panning    = True
            self._pan_origin = event.pos()
            self._pan_start  = QPointF(self._pan)
            return
        if event.button() == Qt.RightButton and self.tool in ("poly", "polyline"):
            self.commit_draft()
            return
        if event.button() != Qt.LeftButton:
            return

        pt = self._to_vec(event.pos())
        if self.tool in ("poly", "polyline"):
            self._draft_pts.append(pt)
            self.update()
            return
        if self.tool == "eraser":
            self._drawing    = True
            self._erase_snap = True
            target           = None if self.erase_all else self.active_layer
            if self.state.erase_at(pt, self.eraser_rad / max(0.2, self._zoom), target, snapshot=True):
                self._erase_snap = False
                self.layers_mutated.emit()
            self.update()
            return

        self._drawing    = True
        self._drag_start = pt
        self._drag_cur   = pt
        if self.tool in ("lasso", "line_free"):
            self._draft_pts = [pt]
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self.tool in ("poly", "polyline"):
            self.commit_draft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pt               = self._to_vec(event.pos())
        self._cursor_vec = pt
        self.status_updated.emit(f"X: {pt[0]:.1f}  Y: {pt[1]:.1f}  |  Zoom: {int(self._zoom * 100)}%")

        if self._panning:
            delta     = event.pos() - self._pan_origin
            self._pan = QPointF(self._pan_start.x() + delta.x(), self._pan_start.y() + delta.y())
            self.update()
            return
        if not self._drawing:
            if self.tool in ("poly", "polyline", "eraser"):
                self.update()
            return

        if self.tool == "eraser":
            target = None if self.erase_all else self.active_layer
            if self.state.erase_at(pt, self.eraser_rad / max(0.2, self._zoom), target, snapshot=self._erase_snap):
                self._erase_snap = False
                self.invalidate_cache()
                self.layers_mutated.emit()
            self.update()
            return
        if self.tool in ("lasso", "line_free"):
            self._draft_pts.append(pt)
        self._drag_cur = pt
        self.update()

    def _commit_release(self) -> bool:
        if self.tool == "lasso" and len(self._draft_pts) >= 3:
            return self.state.add_polygon_region(self.active_layer, self._draft_pts, smooth=True)
        if self.tool == "line_free" and len(self._draft_pts) >= 2:
            return self.state.add_outline_stroke(self.active_layer, self._draft_pts, closed=False)
        if self.tool in ("rect", "ellipse") and self._drag_start is not None and self._drag_cur is not None:
            return self.state.add_shape(self.active_layer, self.tool, self._drag_start, self._drag_cur, self.as_region)
        return False

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            return
        if not self._drawing:
            return
        self._drawing = False
        if self._commit_release():
            self.invalidate_cache()
            self.layers_mutated.emit()

        self._draft_pts  = []
        self._drag_start = None
        self._drag_cur   = None
        self.update()

    def _draw_layer(self, painter: QPainter, lyr: ColourLayer, is_active: bool) -> None:
        alpha = 255 if (is_active or not self.dim_inactive) else 70
        col   = QColor(lyr.hex_color)
        if not col.isValid(): col = QColor("#111111")
        col.setAlpha(alpha)

        if lyr.regions:
            fill_col = QColor(col)
            fill_col.setAlpha(int(alpha * 0.30))
            painter.setBrush(QBrush(fill_col))
            painter.setPen(QPen(col, 1.4 if is_active else 0.9))
            reg_path = QPainterPath()
            for reg in lyr.regions:
                if len(reg.exterior) < 3: continue
                reg_path.moveTo(self._to_scr(reg.exterior[0]))
                for p in reg.exterior[1:]:
                    reg_path.lineTo(self._to_scr(p))
                reg_path.closeSubpath()
            painter.drawPath(reg_path)

        if lyr.outlines:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(col, 1.8 if is_active else 1.1))
            out_path = QPainterPath()
            for poly in lyr.outlines:
                if len(poly.points) < 2: continue
                out_path.moveTo(self._to_scr(poly.points[0]))
                for p in poly.points[1:]:
                    out_path.lineTo(self._to_scr(p))
            painter.drawPath(out_path)

    def _draw_draft(self, painter: QPainter) -> None:
        if self._draft_pts:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#22C55E"), 2.0, Qt.DashLine))
            path = QPainterPath(self._to_scr(self._draft_pts[0]))
            for p in self._draft_pts[1:]:
                path.lineTo(self._to_scr(p))
            if self.tool in ("poly", "polyline") and self._cursor_vec is not None:
                path.lineTo(self._to_scr(self._cursor_vec))
            painter.drawPath(path)
        if self._drag_start is not None and self._drag_cur is not None and self.tool in ("rect", "ellipse"):
            p0, p1 = self._to_scr(self._drag_start), self._to_scr(self._drag_cur)
            rect   = QRectF(p0, p1).normalized()
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#22C55E"), 2.0, Qt.DashLine))
            if self.tool == "ellipse": painter.drawEllipse(rect)
            else: painter.drawRect(rect)
        if self.tool == "eraser" and self._cursor_vec is not None:
            sc = self._to_scr(self._cursor_vec)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#EF4444"), 1.5, Qt.DashLine))
            painter.drawEllipse(sc, self.eraser_rad, self.eraser_rad)

    def _rebuild_cache(self, key: tuple) -> None:
        pix = QPixmap(max(1, self.width()), max(1, self.height()))
        pix.fill(QColor("#F8FAFC"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._ghost_rgb is not None and self.ref_opacity > 0.01:
            h, w = self._ghost_rgb.shape[:2]
            qimg = QImage(self._ghost_rgb.data, w, h, w * 3, QImage.Format_RGB888)
            p.save()
            p.setOpacity(self.ref_opacity)
            p.drawImage(QRectF(self._pan.x(), self._pan.y(), w * self._zoom, h * self._zoom), qimg)
            p.restore()
        for idx, lyr in enumerate(self.state.layers):
            if lyr.enabled:
                self._draw_layer(p, lyr, idx == self.active_layer)
        p.end()
        self._cache_pix = pix
        self._cache_key = key

    def paintEvent(self, _event: QPaintEvent) -> None:
        key = (
            self.width(), self.height(),
            round(self._zoom, 5), round(self._pan.x(), 2), round(self._pan.y(), 2),
            self.active_layer, self.dim_inactive, round(self.ref_opacity, 3),
        )
        if self._cache_pix is None or self._cache_key != key:
            self._rebuild_cache(key)

        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache_pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        self._draw_draft(painter)
        painter.end()


class VectorEditorDialog(QDialog):
    """Dialog for direct editing of a BedObject's ColourLayers with optional ghost reference."""

    def __init__(self, layers: List[ColourLayer], ghost_rgb: Optional[np.ndarray] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PlotterSlicer - Vector / SVG Editor")
        self.resize(1100, 780)

        root        = QVBoxLayout(self)
        self.canvas = VectorCanvas(layers, ghost_rgb=ghost_rgb, parent=self)
        self.canvas.layers_mutated.connect(self._refresh_layer_combo)

        root.addLayout(self._build_layer_bar())
        root.addLayout(self._build_tools_bar())
        root.addLayout(self._build_options_bar())
        root.addWidget(self.canvas, 1)
        root.addLayout(self._build_bottom_bar())

        QShortcut(QKeySequence.Undo, self).activated.connect(self.canvas.undo)
        QShortcut(QKeySequence.Redo, self).activated.connect(self.canvas.redo)
        self._refresh_layer_combo()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.canvas.fit_to_view()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Space:
            self.canvas._space_down = True
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.canvas.commit_draft()
            return
        if event.key() == Qt.Key_Escape:
            self.canvas.cancel_draft()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Space:
            self.canvas._space_down = False
            return
        super().keyReleaseEvent(event)

    def _build_layer_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("Target Layer:"))
        self.layer_combo = QComboBox()
        self.layer_combo.setMinimumWidth(240)
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        row.addWidget(self.layer_combo)

        btn_new = QPushButton("+ New Layer")
        btn_new.clicked.connect(self._on_new_layer)
        row.addWidget(btn_new)

        self.chk_dim = QCheckBox("Dim Inactive Layers")
        self.chk_dim.setChecked(True)
        self.chk_dim.toggled.connect(self._on_dim_toggled)
        row.addWidget(self.chk_dim)

        row.addWidget(QLabel("Ref Opacity:"))
        self.ref_slider = QSlider(Qt.Horizontal)
        self.ref_slider.setRange(0, 80)
        self.ref_slider.setValue(25)
        self.ref_slider.setMaximumWidth(120)
        self.ref_slider.valueChanged.connect(self._on_opacity_changed)
        row.addWidget(self.ref_slider)
        row.addStretch(1)
        return row

    def _build_tools_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        tools = [
            ("Polygon Region", "poly"),
            ("Lasso Region", "lasso"),
            ("Freehand Line", "line_free"),
            ("Polyline", "polyline"),
            ("Rect", "rect"),
            ("Ellipse", "ellipse"),
            ("Vector Eraser", "eraser"),
        ]
        for label, key in tools:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(key == "poly")
            btn.clicked.connect(lambda _c, k=key: self.canvas.set_tool(k))
            self._tool_group.addButton(btn)
            row.addWidget(btn)
        row.addStretch(1)
        return row

    def _build_options_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.chk_as_region = QCheckBox("Shapes: Add as Shaded Region")
        self.chk_as_region.setChecked(True)
        self.chk_as_region.toggled.connect(lambda on: setattr(self.canvas, "as_region", on))
        row.addWidget(self.chk_as_region)

        self.chk_erase_all = QCheckBox("Eraser: All Visible Layers")
        self.chk_erase_all.setChecked(False)
        self.chk_erase_all.toggled.connect(lambda on: setattr(self.canvas, "erase_all", on))
        row.addWidget(self.chk_erase_all)

        row.addWidget(QLabel("Eraser Radius:"))
        self.eraser_spin = QSpinBox()
        self.eraser_spin.setRange(3, 60)
        self.eraser_spin.setValue(12)
        self.eraser_spin.valueChanged.connect(lambda v: setattr(self.canvas, "eraser_rad", float(v)))
        row.addWidget(self.eraser_spin)

        btn_undo = QPushButton("Undo")
        btn_undo.clicked.connect(self.canvas.undo)
        btn_redo = QPushButton("Redo")
        btn_redo.clicked.connect(self.canvas.redo)
        btn_zin  = QPushButton("Zoom +")
        btn_zin.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        btn_zout = QPushButton("Zoom -")
        btn_zout.clicked.connect(lambda: self.canvas.zoom_by(0.8))
        btn_fit  = QPushButton("Fit")
        btn_fit.clicked.connect(self.canvas.fit_to_view)

        for w in (btn_undo, btn_redo, btn_zin, btn_zout, btn_fit):
            row.addWidget(w)
        row.addStretch(1)
        return row

    def _build_bottom_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.status_lbl = QLabel("Polygon/Polyline: Click points, Right-Click/Enter to finish, Esc to cancel")
        self.canvas.status_updated.connect(self.status_lbl.setText)
        row.addWidget(self.status_lbl, 1)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply  = QPushButton("Apply")
        btn_apply.setStyleSheet(
            "QPushButton { background-color: #2E7D32; color: #FFFFFF; font-weight: bold; padding: 6px 18px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #388E3C; }"
        )
        btn_apply.clicked.connect(self.accept)
        row.addWidget(btn_cancel)
        row.addWidget(btn_apply)
        return row

    def _refresh_layer_combo(self) -> None:
        prev = self.canvas.active_layer
        self.layer_combo.blockSignals(True)
        self.layer_combo.clear()
        for idx, lyr in enumerate(self.canvas.state.layers):
            self.layer_combo.addItem(
                _swatch_icon(lyr.hex_color),
                f"{lyr.name} (R:{len(lyr.regions)} L:{len(lyr.outlines)})",
                idx,
            )
        target = max(0, min(prev, len(self.canvas.state.layers) - 1))
        if self.layer_combo.count() > 0:
            self.layer_combo.setCurrentIndex(target)
            self.canvas.active_layer = target
        self.layer_combo.blockSignals(False)

    def _on_layer_changed(self, idx: int) -> None:
        if idx >= 0:
            self.canvas.active_layer = idx
            self.canvas.update()

    def _on_new_layer(self) -> None:
        col = QColorDialog.getColor(QColor("#E63946"), self, "New Layer Colour")
        if not col.isValid(): return
        hx       = col.name().upper()
        name, ok = QInputDialog.getText(self, "New Layer Name", "Layer name:", text=f"{describe_hex_color(hx)} ({hx})")
        if not ok or not name.strip():
            name = f"{describe_hex_color(hx)} ({hx})"
        new_idx = self.canvas.state.add_layer(hx, name.strip())
        self.canvas.active_layer = new_idx
        self._refresh_layer_combo()
        self.canvas.update()

    def _on_dim_toggled(self, on: bool) -> None:
        self.canvas.dim_inactive = on
        self.canvas.update()

    def _on_opacity_changed(self, val: int) -> None:
        self.canvas.ref_opacity = val / 100.0
        self.canvas.update()

    def result_layers(self) -> List[ColourLayer]:
        return copy.deepcopy(self.canvas.state.layers)
