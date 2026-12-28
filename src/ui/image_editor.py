# @author Alexey Ivanov
"""Built-in MS Paint-style raster editor dialog for pre-trace cleanup and recolouring."""

import math
from typing import List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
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
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.vision.image_ops import RasterEditorState, RgbColor


def _hex_to_rgb(hex_color: str) -> RgbColor:
    c = QColor(hex_color)
    return (c.red(), c.green(), c.blue()) if c.isValid() else (0, 0, 0)


def _rgb_to_hex(rgb: RgbColor) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _color_icon(hex_color: str, size: int = 18) -> QIcon:
    pix = QPixmap(size, size)
    c   = QColor(hex_color)
    pix.fill(c if c.isValid() else QColor("#000000"))
    return QIcon(pix)


class PaintCanvas(QWidget):
    """Zoomable, pannable raster canvas supporting Paint tools and selection overlays."""

    color_sampled  = Signal(str)
    status_updated = Signal(str)

    def __init__(self, rgb: np.ndarray, parent=None):
        super().__init__(parent)
        self.state           = RasterEditorState(rgb, max_history=25)
        self.tool:       str = "brush"
        self.color_hex:  str = "#000000"
        self.brush_size: int = 10
        self.tolerance:  int = 24
        self.fill_shape: bool = False

        self._zoom:        float = 1.0
        self._pan:         QPointF = QPointF(20.0, 20.0)
        self._space_down:  bool = False
        self._panning:     bool = False
        self._drawing:     bool = False
        self._pan_origin:  QPoint = QPoint(0, 0)
        self._pan_start:   QPointF = QPointF(0.0, 0.0)
        self._last_img_pt: Tuple[int, int] = (0, 0)
        self._drag_start:  Optional[Tuple[int, int]] = None
        self._drag_cur:    Optional[Tuple[int, int]] = None
        self._selection:   Optional[Tuple[int, int, int, int]] = None
        self._cached_pix:  Optional[QPixmap] = None
        self._pix_dirty:   bool = True

        self.setMinimumSize(640, 480)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def invalidate_image(self) -> None:
        self._pix_dirty = True

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        if tool not in ("select", "crop"):
            self._selection = None
            self.update()

    def set_color(self, hex_color: str) -> None:
        self.color_hex = hex_color.upper()

    def set_space_pan(self, down: bool) -> None:
        self._space_down = down

    def fit_to_view(self) -> None:
        vw = max(1.0, float(self.width()) - 24.0)
        vh = max(1.0, float(self.height()) - 24.0)
        iw = max(1.0, float(self.state.width))
        ih = max(1.0, float(self.state.height))
        self._zoom = min(vw / iw, vh / ih)
        self._pan  = QPointF((self.width() - iw * self._zoom) / 2.0, (self.height() - ih * self._zoom) / 2.0)
        self.update()

    def zoom_by(self, factor: float) -> None:
        cx    = self.width() / 2.0
        cy    = self.height() / 2.0
        old_z = self._zoom
        self._zoom = max(0.15, min(16.0, self._zoom * factor))
        ratio = self._zoom / old_z
        self._pan = QPointF(cx - (cx - self._pan.x()) * ratio, cy - (cy - self._pan.y()) * ratio)
        self.update()

    def _to_img(self, pos: QPoint) -> Tuple[int, int]:
        ix = int((pos.x() - self._pan.x()) / self._zoom)
        iy = int((pos.y() - self._pan.y()) / self._zoom)
        return (ix, iy)

    def _to_widget_rect(self, x0: int, y0: int, x1: int, y1: int) -> QRectF:
        lx, rx = min(x0, x1), max(x0, x1)
        ty, by = min(y0, y1), max(y0, y1)
        return QRectF(
            self._pan.x() + lx * self._zoom,
            self._pan.y() + ty * self._zoom,
            (rx - lx) * self._zoom,
            (by - ty) * self._zoom,
        )

    def cut_selection(self) -> bool:
        if self._selection is None: return False
        ok = self.state.cut_rect(*self._selection, fill_rgb=(255, 255, 255))
        if ok:
            self._selection = None
            self.invalidate_image()
            self.update()
        return ok

    def apply_crop(self) -> bool:
        if self._selection is None: return False
        ok = self.state.crop_rect(*self._selection)
        if ok:
            self._selection = None
            self.invalidate_image()
            self.fit_to_view()
        return ok

    def undo(self) -> None:
        if self.state.undo():
            self._selection = None
            self.invalidate_image()
            self.update()

    def redo(self) -> None:
        if self.state.redo():
            self._selection = None
            self.invalidate_image()
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        pos    = event.position()
        old_z  = self._zoom
        self._zoom = max(0.15, min(16.0, self._zoom * factor))
        ratio  = self._zoom / old_z
        self._pan = QPointF(pos.x() - (pos.x() - self._pan.x()) * ratio, pos.y() - (pos.y() - self._pan.y()) * ratio)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._space_down):
            self._panning    = True
            self._pan_origin = event.pos()
            self._pan_start  = QPointF(self._pan)
            return
        if event.button() != Qt.LeftButton:
            return

        pt = self._to_img(event.pos())
        if self.tool == "eyedropper":
            hx = _rgb_to_hex(self.state.sample_pixel(pt[0], pt[1]))
            self.color_hex = hx
            self.color_sampled.emit(hx)
            return
        if self.tool == "bucket":
            self.state.flood_fill(pt[0], pt[1], _hex_to_rgb(self.color_hex), self.tolerance)
            self.invalidate_image()
            self.update()
            return
        if self.tool in ("brush", "eraser"):
            self.state.push_snapshot()
            col = (255, 255, 255) if self.tool == "eraser" else _hex_to_rgb(self.color_hex)
            self.state.draw_stroke(pt, pt, col, self.brush_size)
            self._paint_cached_stroke(pt, pt, col)
            self._drawing     = True
            self._last_img_pt = pt
            self.update(self._dirty_widget_rect(pt, pt))
            return

        self._drawing    = True
        self._drag_start = pt
        self._drag_cur   = pt
        self.update()

    def _paint_cached_stroke(
        self, p0: Tuple[int, int], p1: Tuple[int, int], col: Tuple[int, int, int]
    ) -> None:
        if self._cached_pix is None or self._pix_dirty:
            self._refresh_cached_pix()
            return
        p   = QPainter(self._cached_pix)
        pen = QPen(QColor(*col), float(max(1, self.brush_size)), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(p0[0], p0[1], p1[0], p1[1])
        p.end()

    def _dirty_widget_rect(self, p0: Tuple[int, int], p1: Tuple[int, int]):
        pad = int(math.ceil((self.brush_size * 0.5 + 4.0) * self._zoom))
        x0  = int(self._pan.x() + min(p0[0], p1[0]) * self._zoom) - pad
        y0  = int(self._pan.y() + min(p0[1], p1[1]) * self._zoom) - pad
        x1  = int(self._pan.x() + max(p0[0], p1[0]) * self._zoom) + pad
        y1  = int(self._pan.y() + max(p0[1], p1[1]) * self._zoom) + pad
        return QRectF(x0, y0, max(4, x1 - x0), max(4, y1 - y0)).toAlignedRect()

    def _refresh_cached_pix(self) -> None:
        rgb  = self.state.rgb
        h, w = rgb.shape[:2]
        qimg = QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888)
        self._cached_pix = QPixmap.fromImage(qimg)
        self._pix_dirty  = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pt = self._to_img(event.pos())
        self.status_updated.emit(f"X: {pt[0]} px  Y: {pt[1]} px  |  {self.state.width}x{self.state.height}  |  Zoom: {int(self._zoom * 100)}%")
        if self._panning:
            delta     = event.pos() - self._pan_origin
            self._pan = QPointF(self._pan_start.x() + delta.x(), self._pan_start.y() + delta.y())
            self.update()
            return
        if not self._drawing:
            return
        if self.tool in ("brush", "eraser"):
            col  = (255, 255, 255) if self.tool == "eraser" else _hex_to_rgb(self.color_hex)
            prev = self._last_img_pt
            self.state.draw_stroke(prev, pt, col, self.brush_size)
            self._paint_cached_stroke(prev, pt, col)
            self._last_img_pt = pt
            self.update(self._dirty_widget_rect(prev, pt))
            return
        self._drag_cur = pt
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            return
        if not self._drawing:
            return
        self._drawing = False
        if self.tool in ("brush", "eraser"):
            self.invalidate_image()
            self.update()
            return
        if self._drag_start is None or self._drag_cur is None:
            return

        p0, p1 = self._drag_start, self._drag_cur
        self._drag_start = None
        self._drag_cur   = None
        if self.tool in ("select", "crop"):
            self._selection = (p0[0], p0[1], p1[0], p1[1])
            self.update()
            return
        self.state.draw_shape(self.tool, p0, p1, _hex_to_rgb(self.color_hex), self.brush_size, self.fill_shape)
        self.invalidate_image()
        self.update()

    def _paint_overlay(self, painter: QPainter) -> None:
        if self._selection is not None:
            col = QColor("#22C55E") if self.tool == "crop" else QColor("#3B82F6")
            painter.setPen(QPen(col, 2.0, Qt.DashLine))
            painter.drawRect(self._to_widget_rect(*self._selection))
        if self._drag_start is None or self._drag_cur is None:
            return
        p0, p1 = self._drag_start, self._drag_cur
        painter.setPen(QPen(QColor(self.color_hex), max(1.0, self.brush_size * self._zoom * 0.5), Qt.DashLine))
        if self.tool == "line":
            painter.drawLine(
                QPointF(self._pan.x() + p0[0] * self._zoom, self._pan.y() + p0[1] * self._zoom),
                QPointF(self._pan.x() + p1[0] * self._zoom, self._pan.y() + p1[1] * self._zoom),
            )
            return
        rect = self._to_widget_rect(p0[0], p0[1], p1[0], p1[1])
        if self.tool == "ellipse":
            painter.drawEllipse(rect)
        else:
            painter.drawRect(rect)

    def paintEvent(self, _event: QPaintEvent) -> None:
        if self._cached_pix is None or self._pix_dirty:
            self._refresh_cached_pix()

        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#181B20"))
        w, h = self._cached_pix.width(), self._cached_pix.height()
        dst  = QRectF(self._pan.x(), self._pan.y(), w * self._zoom, h * self._zoom)
        painter.drawPixmap(dst, self._cached_pix, QRectF(0.0, 0.0, float(w), float(h)))
        painter.setPen(QPen(QColor("#64748B"), 1.0))
        painter.drawRect(dst)
        self._paint_overlay(painter)
        painter.end()


class ImageEditorDialog(QDialog):
    """MS Paint-style dialog for non-destructive pre-trace raster cleanup."""

    def __init__(self, rgb: np.ndarray, quick_colors: Optional[List[str]] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PlotterSlicer - Image Editor (Non-Destructive)")
        self.resize(1040, 760)
        self._quick_colors = quick_colors or []

        root = QVBoxLayout(self)
        self.canvas = PaintCanvas(rgb, self)
        self.canvas.color_sampled.connect(self._set_active_color)

        root.addLayout(self._build_tools_bar())
        root.addLayout(self._build_options_bar())
        root.addLayout(self._build_palette_bar())
        root.addWidget(self.canvas, 1)
        root.addLayout(self._build_bottom_bar())

        QShortcut(QKeySequence.Undo, self).activated.connect(self.canvas.undo)
        QShortcut(QKeySequence.Redo, self).activated.connect(self.canvas.redo)
        self._set_active_color("#000000")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.canvas.fit_to_view()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Space:
            self.canvas.set_space_pan(True)
            return
        if event.key() == Qt.Key_Delete:
            self.canvas.cut_selection()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Space:
            self.canvas.set_space_pan(False)
            return
        super().keyReleaseEvent(event)

    def _build_tools_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        tools = [
            ("Brush", "brush"),
            ("Eraser", "eraser"),
            ("Bucket", "bucket"),
            ("Eyedropper", "eyedropper"),
            ("Line", "line"),
            ("Rect", "rect"),
            ("Ellipse", "ellipse"),
            ("Select", "select"),
            ("Crop", "crop"),
        ]
        for label, key in tools:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(key == "brush")
            btn.clicked.connect(lambda _c, k=key: self.canvas.set_tool(k))
            self._tool_group.addButton(btn)
            row.addWidget(btn)
        row.addStretch(1)
        return row

    def _build_options_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("Size:"))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 80)
        self.size_spin.setValue(10)
        self.size_spin.valueChanged.connect(lambda v: setattr(self.canvas, "brush_size", v))
        row.addWidget(self.size_spin)

        row.addWidget(QLabel("Fill Tol:"))
        self.tol_slider = QSlider(Qt.Horizontal)
        self.tol_slider.setRange(0, 80)
        self.tol_slider.setValue(24)
        self.tol_slider.setMaximumWidth(110)
        self.tol_slider.valueChanged.connect(lambda v: setattr(self.canvas, "tolerance", v))
        row.addWidget(self.tol_slider)

        self.chk_fill = QCheckBox("Fill Shape")
        self.chk_fill.toggled.connect(lambda on: setattr(self.canvas, "fill_shape", on))
        row.addWidget(self.chk_fill)

        btn_cut = QPushButton("Cut Selection")
        btn_cut.clicked.connect(self.canvas.cut_selection)
        btn_crop = QPushButton("Apply Crop")
        btn_crop.clicked.connect(self.canvas.apply_crop)
        btn_undo = QPushButton("Undo")
        btn_undo.clicked.connect(self.canvas.undo)
        btn_redo = QPushButton("Redo")
        btn_redo.clicked.connect(self.canvas.redo)
        btn_zin = QPushButton("Zoom +")
        btn_zin.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        btn_zout = QPushButton("Zoom -")
        btn_zout.clicked.connect(lambda: self.canvas.zoom_by(0.8))
        btn_fit = QPushButton("Fit")
        btn_fit.clicked.connect(self.canvas.fit_to_view)

        for w in (btn_cut, btn_crop, btn_undo, btn_redo, btn_zin, btn_zout, btn_fit):
            row.addWidget(w)
        row.addStretch(1)
        return row

    def _build_palette_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.btn_active_color = QPushButton("Colour: #000000")
        self.btn_active_color.clicked.connect(self._pick_custom_color)
        row.addWidget(self.btn_active_color)

        swatches = ["#000000", "#FFFFFF"]
        for hx in self._quick_colors:
            up = hx.upper()
            if up not in swatches and len(swatches) < 10:
                swatches.append(up)

        for hx in swatches:
            btn = QPushButton()
            btn.setIcon(_color_icon(hx, 18))
            btn.setFixedSize(28, 26)
            btn.setToolTip(hx)
            btn.clicked.connect(lambda _c, c=hx: self._set_active_color(c))
            row.addWidget(btn)
        row.addStretch(1)
        return row

    def _build_bottom_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.status_lbl = QLabel("Space+Drag or Middle-Mouse to pan | Wheel to zoom | Delete to cut selection")
        self.canvas.status_updated.connect(self.status_lbl.setText)
        row.addWidget(self.status_lbl, 1)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply  = QPushButton("Apply & Re-Trace")
        btn_apply.setStyleSheet(
            "QPushButton { background-color: #2E7D32; color: #FFFFFF; font-weight: bold; padding: 6px 16px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #388E3C; }"
        )
        btn_apply.clicked.connect(self.accept)
        row.addWidget(btn_cancel)
        row.addWidget(btn_apply)
        return row

    def _set_active_color(self, hex_color: str) -> None:
        hx = hex_color.upper()
        self.canvas.set_color(hx)
        self.btn_active_color.setIcon(_color_icon(hx, 18))
        self.btn_active_color.setText(f"Colour: {hx}")

    def _pick_custom_color(self) -> None:
        col = QColorDialog.getColor(QColor(self.canvas.color_hex), self, "Pick Paint Colour")
        if col.isValid():
            self._set_active_color(col.name().upper())

    def result_rgb(self) -> np.ndarray:
        return self.canvas.state.rgb.copy()
