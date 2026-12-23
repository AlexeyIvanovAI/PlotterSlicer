"""Main OrcaSlicer-inspired Qt6 window with Slicer and Calibration top tabs."""

from pathlib import Path
from typing import List, Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QTabBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src.core.gcode import generate_gcode
from src.core.optimizer import compute_path_stats
from src.core.settings import ColourLayer, PlotJob, PlotterSettings
from src.hardware.streamer import GCodeStreamer
from src.slicer.calibration import generate_calibration_job
from src.slicer.pipeline import load_raw_layers, process_layers
from src.ui.bed_canvas import BedCanvas
from src.ui.calibration_tab import CalibrationPanel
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
QTabBar {
    background-color: #181B21;
    border-bottom: 1px solid #323844;
}
QTabBar::tab {
    background-color: #20232A;
    color: #9AA4B2;
    padding: 8px 22px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
    font-weight: bold;
}
QTabBar::tab:selected {
    background-color: #2D3542;
    color: #FFFFFF;
    border-bottom: 2px solid #2D8CE0;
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
    """Top-level desktop window combining Slicer, Calibration, 2D canvas, and printer control."""

    TAB_SLICER = 0
    TAB_CALIBRATION = 1

    def __init__(self):
        super().__init__()
        self.setWindowTitle("PlotterSlicer - 2D Pen Plotter Slicer (GPLv3)")
        self.resize(1380, 880)
        self.setStyleSheet(DARK_STYLESHEET)

        self.settings = PlotterSettings()
        self.source_path: Optional[str] = None
        self.raw_layers: List[ColourLayer] = []
        self.slicer_job: Optional[PlotJob] = None
        self.calibration_job: Optional[PlotJob] = None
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
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top mode tab bar: Slicer | Calibration
        self.top_tabs = QTabBar()
        self.top_tabs.addTab("Slicer")
        self.top_tabs.addTab("Calibration")
        self.top_tabs.currentChanged.connect(self._on_tab_changed)
        outer.addWidget(self.top_tabs)

        body = QWidget()
        layout = QHBoxLayout(body)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.settings_panel = SettingsPanel(self.settings)
        self.settings_panel.settings_changed.connect(self.reslice_current)
        self.settings_panel.retrace_requested.connect(self.retrace_current)
        self.settings_panel.layers_changed.connect(self.apply_layer_changes)

        self.calibration_panel = CalibrationPanel()
        self.calibration_panel.test_selected.connect(self._generate_calibration)
        self.calibration_panel.speeds_changed.connect(
            lambda: self._generate_calibration(self.calibration_panel.current_test_key())
        )
        self.calibration_panel.export_gcode_requested.connect(self.export_gcode_dialog)

        self.left_stack = QStackedWidget()
        self.left_stack.addWidget(self.settings_panel)
        self.left_stack.addWidget(self.calibration_panel)
        self.left_stack.setMaximumWidth(350)

        self.canvas = BedCanvas()

        self.printer_panel = PrinterPanel()
        self.printer_panel.start_requested.connect(self.start_plot)
        self.printer_panel.pause_requested.connect(self._pause_plot)
        self.printer_panel.resume_requested.connect(self._resume_plot)
        self.printer_panel.cancel_requested.connect(self._cancel_plot)
        self.printer_panel.estop_requested.connect(self._estop_plot)

        layout.addWidget(self.left_stack)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.printer_panel)
        outer.addWidget(body, 1)
        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.stats_label = QLabel("No file loaded.")
        self.statusBar().addPermanentWidget(self.stats_label)

    def _is_calibration_mode(self) -> bool:
        return self.top_tabs.currentIndex() == self.TAB_CALIBRATION

    def _active_job(self) -> Optional[PlotJob]:
        return self.calibration_job if self._is_calibration_mode() else self.slicer_job

    def _on_tab_changed(self, index: int) -> None:
        self.left_stack.setCurrentIndex(index)
        if index == self.TAB_CALIBRATION:
            self._generate_calibration(self.calibration_panel.current_test_key())
        else:
            self.canvas.render_job(self.slicer_job, self.settings, fit=False)
            self._update_stats()

    def _generate_calibration(self, test_key: str) -> None:
        self.settings_panel.sync_to_settings()
        speeds = self.calibration_panel.selected_speeds()
        self.calibration_job = generate_calibration_job(
            test_key, self.settings, speeds=speeds
        )
        if self._is_calibration_mode():
            self.canvas.render_job(self.calibration_job, self.settings, fit=True)
            self._update_stats()

    # ---------------------------------------------------------------- File I/O

    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Vector or Raster File",
            str(Path.home() / "Desktop"),
            "Supported Files (*.svg *.png *.jpg *.jpeg *.bmp *.webp);;SVG (*.svg);;Images (*.png *.jpg *.jpeg)",
        )
        if path:
            self.top_tabs.setCurrentIndex(self.TAB_SLICER)
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.settings_panel.sync_to_settings()
        try:
            self.raw_layers = load_raw_layers(path, self.settings)
            self.source_path = path
            self.slicer_job = process_layers(path, self.raw_layers, self.settings)
            self.settings_panel.populate_layers(self.slicer_job.layers)
            if not self._is_calibration_mode():
                self.canvas.render_job(self.slicer_job, self.settings, fit=True)
                self._update_stats()
            self.printer_panel.append_log(
                f"Loaded {Path(path).name}: {len(self.slicer_job.layers)} colour layer(s)."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", f"Failed to load file:\n{exc}")

    def retrace_current(self) -> None:
        if not self.source_path:
            return
        self.load_file(self.source_path)

    def reslice_current(self) -> None:
        self.settings_panel.sync_to_settings()
        if self._is_calibration_mode():
            self._generate_calibration(self.calibration_panel.current_test_key())
            return
        if not self.source_path or not self.raw_layers:
            self.canvas.render_job(None, self.settings, fit=False)
            return
        self.slicer_job = process_layers(self.source_path, self.raw_layers, self.settings)
        self.settings_panel.populate_layers(self.slicer_job.layers)
        self.canvas.render_job(self.slicer_job, self.settings, fit=False)
        self._update_stats()

    def apply_layer_changes(self) -> None:
        if not self.raw_layers or self.slicer_job is None:
            return
        order = self.settings_panel.get_layer_order_and_enabled()
        reordered_raw: List[ColourLayer] = []
        for orig_idx, enabled, shading_enabled in order:
            if 0 <= orig_idx < len(self.raw_layers):
                lyr = self.raw_layers[orig_idx]
                lyr.enabled = enabled
                lyr.shading_enabled = shading_enabled
                reordered_raw.append(lyr)
        self.raw_layers = reordered_raw
        self.reslice_current()

    def _update_stats(self) -> None:
        job = self._active_job()
        if job is None:
            self.stats_label.setText("No file loaded.")
            return
        draw_mm, travel_mm, segs = compute_path_stats(job.layers)
        enabled_cnt = sum(1 for lyr in job.layers if lyr.enabled)
        label = (
            job.source_path
            if job.source_path.startswith("calibration:")
            else Path(job.source_path).name
        )
        self.stats_label.setText(
            f"Job: {label}  |  "
            f"Layers: {enabled_cnt}/{len(job.layers)}  |  "
            f"Draw: {draw_mm:.1f} mm  |  Travel: {travel_mm:.1f} mm  |  Segments: {segs}"
        )

    def export_gcode_dialog(self) -> None:
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Export G-code", "Load a file or select a calibration test first.")
            return
        if job.source_path.startswith("calibration:"):
            default_name = job.source_path.replace(":", "_") + ".gcode"
        else:
            default_name = Path(job.source_path).with_suffix(".gcode").name
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Marlin G-code",
            str(Path.home() / "Desktop" / default_name),
            "G-code (*.gcode)",
        )
        if not out_path:
            return
        self.settings_panel.sync_to_settings()
        lines = generate_gcode(
            job, self.settings, include_skirt=not self._is_calibration_mode()
        )
        Path(out_path).write_text("\n".join(lines) + "\n", encoding="ascii")
        self.printer_panel.append_log(f"Exported {len(lines)} G-code lines to {out_path}")

    def export_svg_dialog(self) -> None:
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Export SVG", "Load a file first.")
            return
        default_name = (
            job.source_path.replace(":", "_") + ".svg"
            if job.source_path.startswith("calibration:")
            else Path(job.source_path).stem + "_traced.svg"
        )
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Traced SVG",
            str(Path.home() / "Desktop" / default_name),
            "SVG (*.svg)",
        )
        if not out_path:
            return
        self.settings_panel.sync_to_settings()
        export_job_to_svg(job, self.settings, out_path)
        self.printer_panel.append_log(f"Exported SVG to {out_path}")

    # ---------------------------------------------------------------- Streaming

    def start_plot(self, port: str, baud: int) -> None:
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Start Plot", "Load an SVG/image or select a calibration test first.")
            return
        if self.streamer is not None and self.streamer.isRunning():
            return

        self.settings_panel.sync_to_settings()
        gcode_lines = generate_gcode(
            job, self.settings, include_skirt=not self._is_calibration_mode()
        )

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
        job = self._active_job()
        if job:
            for lyr in job.layers:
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
