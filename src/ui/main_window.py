"""Main OrcaSlicer-inspired Qt6 window for PlotterSlicer."""

from pathlib import Path
from typing import List, Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QToolBar,
    QWidget,
)

from src.core.gcode import generate_gcode
from src.core.optimizer import compute_path_stats
from src.core.settings import ColourLayer, PlotJob, PlotterSettings
from src.hardware.streamer import GCodeStreamer
from src.slicer.pipeline import load_raw_layers, process_layers
from src.ui.bed_canvas import BedCanvas
from src.ui.pen_swap_dialog import PenSwapDialog
from src.ui.printer_panel import PrinterPanel
from src.ui.settings_panel import SettingsPanel
from src.vision.svg_exporter import export_job_to_svg

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #20232A;
    color: #E6E9EF;
    font-size: 12px;
}
QGroupBox {
    border: 1px solid #353B47;
    border-radius: 5px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: bold;
    color: #9CC2E5;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}
QPushButton {
    background-color: #2F3542;
    border: 1px solid #454E5E;
    border-radius: 4px;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #3C4454;
}
QPushButton:disabled {
    background-color: #252932;
    color: #6B7280;
}
QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QPlainTextEdit {
    background-color: #16191F;
    border: 1px solid #3A404D;
    border-radius: 3px;
    padding: 3px;
}
QToolBar {
    background-color: #181B21;
    border-bottom: 1px solid #323844;
    spacing: 6px;
    padding: 4px;
}
QProgressBar {
    border: 1px solid #3A404D;
    border-radius: 3px;
    text-align: center;
    background-color: #16191F;
}
QProgressBar::chunk {
    background-color: #2D8CE0;
}
"""


class MainWindow(QMainWindow):
    """Top-level desktop window combining settings, 2D bed canvas, and printer control."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("PlotterSlicer - 2D Pen Plotter Slicer (GPLv3)")
        self.resize(1360, 860)
        self.setStyleSheet(DARK_STYLESHEET)

        self.settings = PlotterSettings()
        self.source_path: Optional[str] = None
        self.raw_layers: List[ColourLayer] = []
        self.current_job: Optional[PlotJob] = None
        self.streamer: Optional[GCodeStreamer] = None

        self._build_toolbar()
        self._build_layout()
        self._build_statusbar()

        self.canvas.render_job(None, self.settings, fit=True)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main Toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)

        act_open = QAction("Open SVG / Image", self)
        act_open.triggered.connect(self.open_file_dialog)
        tb.addAction(act_open)

        act_export_gcode = QAction("Export G-code", self)
        act_export_gcode.triggered.connect(self.export_gcode_dialog)
        tb.addAction(act_export_gcode)

        act_export_svg = QAction("Export Traced SVG", self)
        act_export_svg.triggered.connect(self.export_svg_dialog)
        tb.addAction(act_export_svg)

        tb.addSeparator()

        self.act_travel = QAction("Show Travel Moves", self)
        self.act_travel.setCheckable(True)
        self.act_travel.setChecked(False)
        self.act_travel.toggled.connect(lambda on: self.canvas.set_show_travel(on))
        tb.addAction(self.act_travel)

        act_fit = QAction("Fit Bed View", self)
        act_fit.triggered.connect(lambda: self.canvas.fit_bed(self.settings))
        tb.addAction(act_fit)

    def _build_layout(self) -> None:
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.settings_panel = SettingsPanel(self.settings)
        self.settings_panel.settings_changed.connect(self.reslice_current)
        self.settings_panel.retrace_requested.connect(self.retrace_current)
        self.settings_panel.layers_changed.connect(self.apply_layer_changes)

        self.canvas = BedCanvas()

        self.printer_panel = PrinterPanel()
        self.printer_panel.start_requested.connect(self.start_plot)
        self.printer_panel.pause_requested.connect(self._pause_plot)
        self.printer_panel.resume_requested.connect(self._resume_plot)
        self.printer_panel.cancel_requested.connect(self._cancel_plot)
        self.printer_panel.estop_requested.connect(self._estop_plot)

        layout.addWidget(self.settings_panel)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.printer_panel)
        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.stats_label = QLabel("No file loaded.")
        self.statusBar().addPermanentWidget(self.stats_label)

    # ---------------------------------------------------------------- File I/O

    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Vector or Raster File",
            str(Path.home() / "Desktop"),
            "Supported Files (*.svg *.png *.jpg *.jpeg *.bmp *.webp);;SVG (*.svg);;Images (*.png *.jpg *.jpeg)",
        )
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.settings_panel.sync_to_settings()
        try:
            self.raw_layers = load_raw_layers(path, self.settings)
            self.source_path = path
            self.current_job = process_layers(path, self.raw_layers, self.settings)
            self.settings_panel.populate_layers(self.current_job.layers)
            self.canvas.render_job(self.current_job, self.settings, fit=True)
            self._update_stats()
            self.printer_panel.append_log(
                f"Loaded {Path(path).name}: {len(self.current_job.layers)} colour layer(s)."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", f"Failed to load file:\n{exc}")

    def retrace_current(self) -> None:
        if not self.source_path:
            return
        self.load_file(self.source_path)

    def reslice_current(self) -> None:
        if not self.source_path or not self.raw_layers:
            self.canvas.render_job(None, self.settings, fit=False)
            return
        self.settings_panel.sync_to_settings()
        self.current_job = process_layers(self.source_path, self.raw_layers, self.settings)
        self.settings_panel.populate_layers(self.current_job.layers)
        self.canvas.render_job(self.current_job, self.settings, fit=False)
        self._update_stats()

    def apply_layer_changes(self) -> None:
        if not self.raw_layers or self.current_job is None:
            return
        order = self.settings_panel.get_layer_order_and_enabled()
        reordered_raw: List[ColourLayer] = []
        for orig_idx, enabled in order:
            if 0 <= orig_idx < len(self.raw_layers):
                lyr = self.raw_layers[orig_idx]
                lyr.enabled = enabled
                reordered_raw.append(lyr)
        self.raw_layers = reordered_raw
        self.reslice_current()

    def _update_stats(self) -> None:
        if self.current_job is None:
            self.stats_label.setText("No file loaded.")
            return
        draw_mm, travel_mm, segs = compute_path_stats(self.current_job.layers)
        enabled_cnt = sum(1 for lyr in self.current_job.layers if lyr.enabled)
        self.stats_label.setText(
            f"File: {Path(self.current_job.source_path).name}  |  "
            f"Layers: {enabled_cnt}/{len(self.current_job.layers)}  |  "
            f"Draw: {draw_mm:.1f} mm  |  Travel: {travel_mm:.1f} mm  |  Segments: {segs}"
        )

    def export_gcode_dialog(self) -> None:
        if self.current_job is None:
            QMessageBox.information(self, "Export G-code", "Load a file first.")
            return
        default_name = Path(self.current_job.source_path).with_suffix(".gcode").name
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Marlin G-code",
            str(Path.home() / "Desktop" / default_name),
            "G-code (*.gcode)",
        )
        if not out_path:
            return
        self.settings_panel.sync_to_settings()
        lines = generate_gcode(self.current_job, self.settings)
        Path(out_path).write_text("\n".join(lines) + "\n", encoding="ascii")
        self.printer_panel.append_log(f"Exported {len(lines)} G-code lines to {out_path}")

    def export_svg_dialog(self) -> None:
        if self.current_job is None:
            QMessageBox.information(self, "Export SVG", "Load a file first.")
            return
        default_name = Path(self.current_job.source_path).stem + "_traced.svg"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Traced SVG",
            str(Path.home() / "Desktop" / default_name),
            "SVG (*.svg)",
        )
        if not out_path:
            return
        self.settings_panel.sync_to_settings()
        export_job_to_svg(self.current_job, self.settings, out_path)
        self.printer_panel.append_log(f"Exported SVG to {out_path}")

    # ---------------------------------------------------------------- Streaming

    def start_plot(self, port: str, baud: int) -> None:
        if self.current_job is None:
            QMessageBox.information(self, "Start Plot", "Load an SVG or image first.")
            return
        if self.streamer is not None and self.streamer.isRunning():
            return

        self.settings_panel.sync_to_settings()
        gcode_lines = generate_gcode(self.current_job, self.settings)

        self.streamer = GCodeStreamer(
            port=port,
            baud_rate=baud,
            gcode_lines=gcode_lines,
            z_draw_mm=self.settings.z_draw_mm,
            z_travel_mm=self.settings.z_travel_mm,
            feed_z=self.settings.feed_z,
            parent=self,
        )
        self.streamer.progress_changed.connect(self.printer_panel.set_progress)
        self.streamer.log_message.connect(self.printer_panel.append_log)
        self.streamer.state_changed.connect(self.printer_panel.set_state)
        self.streamer.initial_z_pause.connect(self._show_initial_z_dialog)
        self.streamer.pen_swap_pause.connect(self._show_pen_swap_dialog)
        self.streamer.failed.connect(
            lambda err: QMessageBox.warning(self, "Printer Error", err)
        )
        self.streamer.start()

    def _show_initial_z_dialog(self, current_z: float) -> None:
        if self.streamer is None:
            return
        first_color = "#111111"
        first_name = "First Pen"
        if self.current_job:
            for lyr in self.current_job.layers:
                if lyr.enabled:
                    first_color = lyr.hex_color
                    first_name = lyr.name
                    break

        dlg = PenSwapDialog(
            title="Initial Pen Height Adjustment",
            message=(
                f"Head is centered at Z_DRAW ({current_z:.2f} mm).\n"
                f"Load pen: {first_name} ({first_color}).\n"
                "Adjust Z_DRAW if needed, then click Continue Plotting."
            ),
            hex_color=first_color,
            current_z_draw=current_z,
            z_travel=self.settings.z_travel_mm,
            on_test_z=self.streamer.send_test_z,
            parent=self,
        )
        if dlg.exec() == PenSwapDialog.Accepted:
            new_z = dlg.selected_z_draw()
            self.settings_panel.set_z_draw(new_z)
            self.streamer.continue_from_modal(new_z)
        else:
            self.streamer.request_cancel()

    def _show_pen_swap_dialog(self, hex_color: str, layer_name: str, current_z: float) -> None:
        if self.streamer is None:
            return
        dlg = PenSwapDialog(
            title="Pen Swap Required",
            message=(
                f"Layer complete. Head parked at ({self.settings.swap_park_x:.0f}, "
                f"{self.settings.swap_park_y:.0f}).\n"
                f"Load next pen: {layer_name} ({hex_color}).\n"
                "Test or adjust Z_DRAW if needed, then click Continue Plotting."
            ),
            hex_color=hex_color,
            current_z_draw=current_z,
            z_travel=self.settings.z_travel_mm,
            on_test_z=self.streamer.send_test_z,
            parent=self,
        )
        if dlg.exec() == PenSwapDialog.Accepted:
            new_z = dlg.selected_z_draw()
            self.settings_panel.set_z_draw(new_z)
            self.streamer.continue_from_modal(new_z)
        else:
            self.streamer.request_cancel()

    def _pause_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_pause()

    def _resume_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_resume()

    def _cancel_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_cancel()

    def _estop_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.emergency_stop()
