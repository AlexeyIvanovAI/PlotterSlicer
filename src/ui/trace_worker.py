# @author Alexey Ivanov
"""Background QThread raster/SVG trace worker and dual-purpose ProgressButton widget."""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRectF, QThread, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QPushButton

from src.core.settings import VECTORIZE_CBN, PlotterSettings
from src.slicer.svg_parser import parse_svg
from src.vision.colour_by_number import generate_cbn_document
from src.vision.raster_tracer import _load_rgb_array, trace_raster_image


class ProgressButton(QPushButton):
    """PushButton that doubles as a live 0-100% painted progress bar during tracing."""

    def __init__(self, idle_text: str = "Re-Trace Image", parent=None):
        super().__init__(idle_text, parent)
        self._idle_text = idle_text
        self._progress  = 0
        self._busy      = False
        self.setMinimumHeight(30)

    def set_progress(self, pct: int, label: str) -> None:
        self._progress = max(0, min(100, int(pct)))
        self._busy     = self._progress < 100
        self.setText(label)
        self.setEnabled(not self._busy)
        self.update()

    def reset_idle(self) -> None:
        self._progress = 0
        self._busy     = False
        self.setText(self._idle_text)
        self.setEnabled(True)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._progress <= 0:
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()

        painter.fillRect(rect, QColor("#262B33"))
        fill_w = rect.width() * (self._progress / 100.0)
        fill_c = QColor("#2E7D32") if self._progress >= 100 else QColor("#2563EB")
        painter.fillRect(QRectF(0.0, 0.0, fill_w, float(rect.height())), fill_c)

        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(rect, Qt.AlignCenter, self.text())
        painter.end()


class TraceWorker(QThread):
    """Runs SVG parsing or raster tracing off the GUI thread with stage progress updates."""

    progress       = Signal(int, str)
    finished_trace = Signal(int, list, object)
    failed         = Signal(int, str)

    def __init__(self, obj_id: int, path: str, settings: PlotterSettings, parent=None):
        super().__init__(parent)
        self._obj_id   = obj_id
        self._path     = path
        self._settings = settings

    def run(self) -> None:
        try:
            ext = Path(self._path).suffix.lower()
            if ext == ".svg":
                self.progress.emit(30, "Loading SVG (30%)")
                layers = parse_svg(self._path, curve_steps=self._settings.curve_steps)
                self.progress.emit(100, "Done (100%)")
                self.finished_trace.emit(self._obj_id, layers, None)
                return

            if self._settings.vectorize_mode == VECTORIZE_CBN:
                self.progress.emit(10, "Tracing: Loading image (10%)")
                rgb = _load_rgb_array(self._path)
                doc = generate_cbn_document(rgb, self._path, self._settings, progress_cb=self.progress.emit)
                self.finished_trace.emit(self._obj_id, [], doc)
                return

            layers = trace_raster_image(self._path, self._settings, progress_cb=self.progress.emit)
            self.finished_trace.emit(self._obj_id, layers, None)
        except Exception as exc:
            self.failed.emit(self._obj_id, str(exc))
