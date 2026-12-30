# @author Alexey Ivanov
"""Main OrcaSlicer-inspired Qt6 window with multi-object plate, Global/Objects sidebar, and TraceWorker."""

from pathlib import Path
from typing import List, Optional, Set, Tuple

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QAction, QColor, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src.core.config_store import load_user_config, save_config_section
from src.core.gcode import generate_gcode
from src.core.plate import BedObject, build_plate_job, effective_settings, init_object_placement
from src.core.plot_checkpoint import PlotCheckpointManager, build_resume_gcode
from src.core.region_ops import (
    add_custom_color_layer,
    reassign_region,
    split_layer_into_subcategories,
    split_region_to_new_layer,
)
from src.core.settings import VECTORIZE_CBN, ColourLayer, PlotJob, PlotterSettings
from src.core.time_estimator import estimate_gcode_time, format_duration
from src.core.updater import ReleaseInfo
from src.hardware.streamer import GCodeStreamer  # TODO: SdListWorker disabled for now
from src.slicer.calibration import generate_calibration_job
from src.ui.bed_canvas import BedCanvas
from src.ui.calibration_tab import CalibrationPanel
from src.ui.image_editor import ImageEditorDialog
from src.ui.import_worker import ImportWorker
from src.ui.pen_swap_dialog import PenSwapDialog
from src.ui.printer_panel import PrinterPanel
from src.ui.settings_panel import SettingsPanel
from src.ui.styles import DARK_STYLESHEET
from src.ui.slice_worker import SliceWorker
from src.ui.trace_worker import TraceWorker
from src.ui.update_dialog import UpdateDialog
from src.ui.update_worker import UpdateCheckWorker
from src.ui.vector_editor import VectorEditorDialog
from src.vision.colour_by_number import CbnPaletteEntry, describe_hex_color
from src.vision.raster_tracer import _load_rgb_array
from src.vision.svg_exporter import export_job_to_png, export_job_to_svg


class MainWindow(QMainWindow):
    """Top-level desktop window combining multi-object Slicer, Calibration toggle, canvas, and printer."""

    PANEL_SLICER      = 0
    PANEL_CALIBRATION = 1

    def __init__(self):
        super().__init__()
        self.setWindowTitle("PlotterSlicer - 2D Pen Plotter Slicer (GPLv3)")
        self.resize(1380, 880)
        self.setStyleSheet(DARK_STYLESHEET)

        self.settings         = PlotterSettings()
        load_user_config(self.settings)
        self.objects:         List[BedObject]         = []
        self.selected_obj_id: Optional[int]           = None
        self._next_obj_id:    int                     = 1
        self._pending_center: Set[int]                = set()
        self._import_worker:  Optional[ImportWorker]       = None
        self._trace_worker:   Optional[TraceWorker]        = None
        self._slice_worker:   Optional[SliceWorker]        = None
        self._update_worker:  Optional[UpdateCheckWorker]  = None
        self._manual_update_check: bool                    = False
        self._trace_queue:    List[int]                    = []
        self._pending_slice_after_trace: bool              = False
        self._last_hits_sig:  Optional[tuple]              = None
        self.slicer_job:      Optional[PlotJob]            = None
        self.calibration_job: Optional[PlotJob]            = None
        self.streamer:        Optional[GCodeStreamer]      = None
        # TODO: SD card workflow disabled for now
        # self._sd_list_worker: Optional[SdListWorker]  = None
        self.is_sliced:            bool                                   = False
        self._pending_after_slice: Optional[Tuple[str, Optional[tuple]]] = None
        self.checkpoint_mgr                                               = PlotCheckpointManager()

        help_menu = self.menuBar().addMenu("Help")
        act_check_updates = QAction("Check for Updates...", self)
        act_check_updates.triggered.connect(lambda: self.check_for_updates(manual=True))
        help_menu.addAction(act_check_updates)

        self._build_toolbar()
        self._build_layout()
        self._build_statusbar()
        self._refresh_resume_ui()

        self.canvas.set_prepare_mode(True)
        self.canvas.render_job(None, self.settings, fit=True)
        if self.settings.update_check_on_startup:
            QTimer.singleShot(2500, lambda: self.check_for_updates(manual=False))

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main Toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)

        act_open = QAction("Add SVG / Image", self)
        act_open.triggered.connect(self.open_file_dialog)
        tb.addAction(act_open)

        act_export_gcode = QAction("Export G-code", self)
        act_export_gcode.triggered.connect(self.export_gcode_dialog)
        tb.addAction(act_export_gcode)

        act_export_svg = QAction("Export Traced SVG", self)
        act_export_svg.triggered.connect(self.export_svg_dialog)
        tb.addAction(act_export_svg)

        act_export_png = QAction("Export Preview PNG", self)
        act_export_png.triggered.connect(self.export_png_dialog)
        tb.addAction(act_export_png)

        tb.addSeparator()

        self.act_undo = QAction("Undo", self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        self.act_undo.triggered.connect(self.undo_selected)
        tb.addAction(self.act_undo)

        self.act_redo = QAction("Redo", self)
        self.act_redo.setShortcuts([QKeySequence.Redo, QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.act_redo.triggered.connect(self.redo_selected)
        tb.addAction(self.act_redo)

        tb.addSeparator()

        self.act_calibration = QAction("Calibration", self)
        self.act_calibration.setCheckable(True)
        self.act_calibration.setChecked(False)
        self.act_calibration.toggled.connect(self._on_calibration_toggled)
        tb.addAction(self.act_calibration)

        self.act_travel = QAction("Show Travel Moves", self)
        self.act_travel.setCheckable(True)
        self.act_travel.setChecked(False)
        self.act_travel.toggled.connect(lambda on: self.canvas.set_show_travel(on))
        tb.addAction(self.act_travel)

        act_fit = QAction("Fit Bed View", self)
        act_fit.triggered.connect(lambda: self.canvas.fit_bed(self.settings))
        tb.addAction(act_fit)

        tb.addSeparator()

        self.btn_slice = QPushButton("Slice")
        self.btn_slice.setStyleSheet(
            "QPushButton { background-color: #2E7D32; color: #FFFFFF; font-weight: bold; "
            "padding: 5px 16px; border-radius: 4px; } "
            "QPushButton:hover { background-color: #388E3C; }"
        )
        self.btn_slice.clicked.connect(self.slice_current)
        tb.addWidget(self.btn_slice)

        self.chk_auto_trace_before_slice = QCheckBox("Auto-trace before Slice")
        self.chk_auto_trace_before_slice.setChecked(True)
        self.chk_auto_trace_before_slice.setStyleSheet("padding-left: 6px;")
        tb.addWidget(self.chk_auto_trace_before_slice)

        self.mode_badge = QLabel(" PREPARE ")
        self.mode_badge.setStyleSheet("color: #F59E0B; font-weight: bold; padding-left: 6px;")
        tb.addWidget(self.mode_badge)

    def _build_error_banner(self) -> QFrame:
        banner = QFrame()
        banner.setVisible(False)
        banner.setStyleSheet(
            "QFrame { background-color: #450A0A; border: 1px solid #DC2626; border-radius: 4px; }"
            "QLabel { color: #FEE2E2; border: none; }"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(8)
        self.error_banner_label = QLabel("")
        self.error_banner_label.setWordWrap(True)
        self.btn_banner_resume = QPushButton("Reconnect & Resume")
        self.btn_banner_resume.setStyleSheet("background-color: #B45309; color: #FFFFFF; font-weight: bold; padding: 4px 10px;")
        self.btn_banner_resume.clicked.connect(self._on_banner_resume_clicked)
        self.btn_banner_dismiss = QPushButton("Dismiss")
        self.btn_banner_dismiss.clicked.connect(lambda: self.error_banner.setVisible(False))
        row.addWidget(self.error_banner_label, 1)
        row.addWidget(self.btn_banner_resume)
        row.addWidget(self.btn_banner_dismiss)
        return banner

    def _build_layout(self) -> None:
        central = QWidget()
        outer   = QVBoxLayout(central)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        self.error_banner = self._build_error_banner()
        outer.addWidget(self.error_banner)

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        outer.addLayout(layout, 1)

        self.settings_panel = SettingsPanel(self.settings)
        self.settings_panel.settings_changed.connect(self.reslice_current)
        self.settings_panel.retrace_requested.connect(self.retrace_current)
        self.settings_panel.raster_settings_changed.connect(self._on_raster_dirty)
        self.settings_panel.preset_applied.connect(self._on_raster_dirty)
        self.settings_panel.layers_changed.connect(self.apply_layer_changes)
        self.settings_panel.cbn_palette_changed.connect(self._on_cbn_palette_changed)
        self.settings_panel.cbn_merge_requested.connect(self._on_cbn_merge)
        self.settings_panel.cbn_color_edit_requested.connect(self._on_cbn_color_edit)
        self.settings_panel.cbn_add_color_requested.connect(self._on_cbn_add_color)
        self.settings_panel.layer_color_edit_requested.connect(self._on_layer_color_edit)
        self.settings_panel.layer_selected.connect(self._on_layer_selected)
        self.settings_panel.layer_props_changed.connect(self._on_layer_props_changed)
        self.settings_panel.layer_merge_requested.connect(self._on_layer_merge)
        self.settings_panel.add_object_requested.connect(self.open_file_dialog)
        self.settings_panel.delete_object_requested.connect(self.delete_selected_object)
        self.settings_panel.lock_object_toggled.connect(self._toggle_lock_image)
        self.settings_panel.lock_boundary_toggled.connect(self._toggle_lock_boundary)
        self.settings_panel.auto_center_image_requested.connect(self.auto_center_artwork)
        self.settings_panel.auto_center_bound_requested.connect(self.auto_center_boundary)
        self.settings_panel.object_selected.connect(self._select_object)
        self.settings_panel.object_visibility_changed.connect(self._on_object_visibility)
        self.settings_panel.object_transform_edited.connect(self._on_object_transform_edited)
        self.settings_panel.edit_image_requested.connect(self._open_image_editor)
        self.settings_panel.edit_vectors_requested.connect(self._open_vector_editor)
        self.settings_panel.reset_image_requested.connect(self._reset_object_image)
        self.settings_panel.save_bed_settings_requested.connect(lambda: self._save_config_section("bed_scaling"))
        self.settings_panel.save_pen_settings_requested.connect(lambda: self._save_config_section("pen_speeds"))
        self.settings_panel.auto_bw_toggled.connect(self._on_auto_bw_toggled)
        self.settings_panel.plot_numbers_toggled.connect(self._on_plot_numbers_toggled)
        self.settings_panel.add_custom_color_requested.connect(self._on_add_custom_color_layer)
        self.settings_panel.layer_split_requested.connect(self._on_layer_split)
        self.settings_panel.object_shading_pattern_changed.connect(self._on_object_shading_pattern)
        self.settings_panel.object_shading_angle_changed.connect(self._on_object_shading_angle)
        self.settings_panel.preset_layer_states_loaded.connect(self._on_preset_layer_states_loaded)
        self.settings_panel.check_updates_requested.connect(lambda: self.check_for_updates(manual=True))
        self.settings_panel.update_startup_toggled.connect(self._on_update_startup_toggled)

        self.calibration_panel = CalibrationPanel()
        self.calibration_panel.test_selected.connect(self._generate_calibration)
        self.calibration_panel.speeds_changed.connect(
            lambda: self._generate_calibration(self.calibration_panel.current_test_key())
        )
        self.calibration_panel.export_gcode_requested.connect(self.export_gcode_dialog)

        self.left_stack = QStackedWidget()
        self.left_stack.addWidget(self.settings_panel)
        self.left_stack.addWidget(self.calibration_panel)
        self.settings_panel.sidebar_width_changed.connect(self._on_sidebar_width_changed)
        self._on_sidebar_width_changed(self.settings_panel.preferred_width_for_tab(0))

        self.canvas = BedCanvas()
        self.canvas.object_selected.connect(self._select_object)
        self.canvas.region_clicked.connect(self._on_cbn_region_clicked)
        self.canvas.region_context_menu.connect(self._on_region_context_menu)
        self.canvas.artwork_moved.connect(self._on_artwork_moved)
        self.canvas.artwork_scaled.connect(self._on_artwork_scaled)
        self.canvas.boundary_changed.connect(self._on_boundary_changed)

        self.printer_panel = PrinterPanel()
        self.printer_panel.start_requested.connect(self.start_plot)
        # TODO: SD card workflow disabled for now
        # self.printer_panel.sd_print_requested.connect(self.start_sd_print)
        # self.printer_panel.refresh_sd_files_requested.connect(self.refresh_sd_files)
        # self.printer_panel.print_existing_sd_requested.connect(self.start_existing_sd_print)
        self.printer_panel.resume_interrupted_requested.connect(self.resume_interrupted_plot)
        self.printer_panel.pause_requested.connect(self._pause_plot)
        self.printer_panel.resume_requested.connect(self._resume_plot)
        self.printer_panel.cancel_requested.connect(self._cancel_plot)
        self.printer_panel.estop_requested.connect(self._estop_plot)

        layout.addWidget(self.left_stack)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.printer_panel)
        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.import_progress = QProgressBar()
        self.import_progress.setRange(0, 100)
        self.import_progress.setFixedWidth(210)
        self.import_progress.setVisible(False)
        self.statusBar().addWidget(self.import_progress)
        self.stats_label = QLabel("No objects on plate.")
        self.statusBar().addPermanentWidget(self.stats_label)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Delete and not self._is_calibration_mode():
            self.delete_selected_object()
            event.accept()
            return
        super().keyPressEvent(event)

    # ---- Mode & Object Helpers ----

    def _is_calibration_mode(self) -> bool:
        return self.act_calibration.isChecked()

    def _active_job(self) -> Optional[PlotJob]:
        return self.calibration_job if self._is_calibration_mode() else self.slicer_job

    def _selected_object(self) -> Optional[BedObject]:
        if self.selected_obj_id is None: return None
        return next((o for o in self.objects if o.object_id == self.selected_obj_id), None)

    def _find_object(self, obj_id: int) -> Optional[BedObject]:
        return next((o for o in self.objects if o.object_id == obj_id), None)

    def _on_sidebar_width_changed(self, width: int) -> None:
        if not self._is_calibration_mode():
            self.left_stack.setFixedWidth(width)

    def _on_calibration_toggled(self, active: bool) -> None:
        self.left_stack.setCurrentIndex(self.PANEL_CALIBRATION if active else self.PANEL_SLICER)
        if active:
            self.left_stack.setFixedWidth(360)
            self.canvas.set_prepare_mode(False)
            self._generate_calibration(self.calibration_panel.current_test_key())
            return
        self._on_sidebar_width_changed(
            self.settings_panel.preferred_width_for_tab(self.settings_panel.tabs.currentIndex())
        )
        self.canvas.set_prepare_mode(not self.is_sliced)
        self.canvas.render_job(self.slicer_job, self.settings, fit=False)
        self._update_stats()

    def _generate_calibration(self, test_key: str) -> None:
        self.settings_panel.sync_to_settings()
        speeds = self.calibration_panel.selected_speeds()
        self.calibration_job = generate_calibration_job(test_key, self.settings, speeds=speeds)
        if self._is_calibration_mode():
            self.canvas.render_job(self.calibration_job, self.settings, fit=True)
            self._update_stats()

    def _set_slice_state(self, sliced: bool) -> None:
        self.is_sliced = sliced
        if not self._is_calibration_mode():
            self.canvas.set_prepare_mode(not sliced)
        if sliced:
            self.mode_badge.setText(" SLICED ")
            self.mode_badge.setStyleSheet("color: #4ADE80; font-weight: bold; padding-left: 6px;")
        else:
            self.mode_badge.setText(" PREPARE (Unsliced) ")
            self.mode_badge.setStyleSheet("color: #F59E0B; font-weight: bold; padding-left: 6px;")

    def _refresh_object_sidebar(self) -> None:
        self.settings_panel.populate_objects(self.objects, self.selected_obj_id)
        obj = self._selected_object()
        self.settings_panel.set_object_transform_readout(obj)
        if obj is not None and obj.cbn_doc is not None:
            self.settings_panel.populate_cbn_palette(obj.cbn_doc.palette)
        else:
            self.settings_panel.populate_cbn_palette([])
        self.settings_panel.populate_layers(obj.raw_layers if obj is not None else [])

    def _rebuild_plate(self, slice_mode: bool = False, fit: bool = False) -> None:
        if not slice_mode:
            self._pending_after_slice = None
        self._set_slice_state(slice_mode)
        if not self.objects:
            self.slicer_job = None
            self.canvas.set_plate_objects({}, None, {})
            self.canvas.set_region_hit_polys([])
            if not self._is_calibration_mode():
                self.canvas.render_job(None, self.settings, fit=fit)
                self._update_stats()
            return

        job, obj_bounds, hits = build_plate_job(self.objects, self.settings, slice_mode=slice_mode)
        self.slicer_job       = job
        lock_map              = {o.object_id: o.locked for o in self.objects}
        previews = [
            (obj_bounds[o.object_id], o.edited_rgb if o.edited_rgb is not None else o.preview_rgb)
            for o in self.objects
            if o.visible and o.is_raster and not o.raw_layers and o.object_id in obj_bounds
            and (o.edited_rgb is not None or o.preview_rgb is not None)
        ] if not slice_mode else []
        self.canvas.set_untraced_previews(previews)
        self.canvas.set_plate_objects(obj_bounds, self.selected_obj_id, lock_map)
        hits_sig = tuple(
            (o.object_id, o.visible, round(o.center_x_mm, 3), round(o.center_y_mm, 3), round(o.scale, 4), len(hits))
            for o in self.objects
        )
        if hits_sig != self._last_hits_sig:
            self._last_hits_sig = hits_sig
            self.canvas.set_region_hit_polys(hits)
        if not self._is_calibration_mode():
            self.canvas.render_job(self.slicer_job, self.settings, fit=fit)
            self._update_stats()

    # ---- Object Placement & Boundary Controls ----

    def _toggle_lock_image(self, locked: bool) -> None:
        self.settings.lock_image = locked
        obj = self._selected_object()
        if obj is not None:
            obj.locked = locked
            self._refresh_object_sidebar()
            self._rebuild_plate(slice_mode=False, fit=False)

    def _toggle_lock_boundary(self, locked: bool) -> None:
        self.settings.lock_boundary = locked
        if not self._is_calibration_mode():
            self.canvas.render_job(self.slicer_job, self.settings, fit=False)

    def auto_center_artwork(self) -> None:
        obj = self._selected_object()
        if obj is None: return
        init_object_placement(obj, self.settings)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def auto_center_boundary(self) -> None:
        self.settings_panel.sync_to_settings()
        _bx, _by, bw, bh = self.settings.boundary_rect()
        self.settings.bound_x_mm = max(0.0, (self.settings.bed_width_mm - bw) / 2.0)
        self.settings.bound_y_mm = max(0.0, (self.settings.bed_height_mm - bh) / 2.0)
        self._set_slice_state(False)
        if not self._is_calibration_mode():
            self.canvas.render_job(self.slicer_job, self.settings, fit=False)
            self._update_stats()

    def _select_object(self, obj_id: int) -> None:
        if self._find_object(obj_id) is None: return
        self.selected_obj_id = obj_id
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=self.is_sliced, fit=False)

    def _on_object_visibility(self, obj_id: int, visible: bool) -> None:
        obj = self._find_object(obj_id)
        if obj is None: return
        obj.visible = visible
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_object_transform_edited(self, cx: float, cy: float, sc: float) -> None:
        obj = self._selected_object()
        if obj is None or obj.locked: return
        obj.center_x_mm = cx
        obj.center_y_mm = cy
        obj.scale       = max(0.01, sc)
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_artwork_moved(self, obj_id: int, dx: float, dy: float) -> None:
        obj = self._find_object(obj_id)
        if obj is None or obj.locked: return
        obj.center_x_mm += dx
        obj.center_y_mm += dy
        self.settings_panel.set_object_transform_readout(obj)
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_artwork_scaled(self, obj_id: int, factor: float, new_cx: float, new_cy: float) -> None:
        obj = self._find_object(obj_id)
        if obj is None or obj.locked: return
        obj.scale       = max(0.01, min(20.0, obj.scale * factor))
        obj.center_x_mm = new_cx
        obj.center_y_mm = new_cy
        self.settings_panel.set_object_transform_readout(obj)
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_boundary_changed(self, bx: float, by: float, bw: float, bh: float) -> None:
        self.settings.bound_x_mm      = bx
        self.settings.bound_y_mm      = by
        self.settings.print_width_mm  = bw
        self.settings.print_height_mm = bh
        self.settings_panel.set_boundary_size(bw, bh)
        self._set_slice_state(False)
        self.canvas.render_job(self.slicer_job, self.settings, fit=False)
        self._update_stats()

    def undo_selected(self) -> None:
        obj = self._selected_object()
        if obj is None or not obj.history.undo(obj):
            return
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)
        self.statusBar().showMessage(f"Undo ({obj.name})", 2000)

    def redo_selected(self) -> None:
        obj = self._selected_object()
        if obj is None or not obj.history.redo(obj):
            return
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)
        self.statusBar().showMessage(f"Redo ({obj.name})", 2000)

    def delete_selected_object(self) -> None:
        if self.selected_obj_id is None: return
        self._trace_queue.clear()
        self._pending_slice_after_trace = False
        removed = self._find_object(self.selected_obj_id)
        if removed is not None:
            removed.history.clear()
            removed.edited_rgb  = None
            removed.preview_rgb = None
        self.objects = [o for o in self.objects if o.object_id != self.selected_obj_id]
        self.selected_obj_id = self.objects[-1].object_id if self.objects else None
        if not self.objects:
            self.canvas.clear_cache()
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    # ---- File I/O & Background Tracing ----

    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Add Vector or Raster File to Bed",
            str(Path.home() / "Desktop"),
            "Supported Files (*.svg *.png *.jpg *.jpeg *.bmp *.webp);;SVG (*.svg);;Images (*.png *.jpg *.jpeg)",
        )
        if path:
            if self._is_calibration_mode():
                self.act_calibration.setChecked(False)
            self.load_file(path)

    @staticmethod
    def _cleanup_worker(worker) -> None:
        if worker is None:
            return
        worker.blockSignals(True)
        if worker.isRunning():
            worker.wait(5000)
        worker.deleteLater()

    def _start_trace_worker(self, obj: BedObject, center_on_finish: bool) -> None:
        if self._trace_worker is not None and self._trace_worker.isRunning():
            self.printer_panel.append_log("Trace already running; please wait.")
            return
        self._cleanup_worker(self._trace_worker)
        if center_on_finish:
            self._pending_center.add(obj.object_id)

        eff = effective_settings(obj, self.settings)
        self.settings_panel.btn_retrace.set_progress(5, "Tracing: Starting (5%)")
        self._trace_worker = TraceWorker(
            obj.object_id, obj.source_path, eff, rgb_override=obj.edited_rgb, parent=self
        )
        self._trace_worker.progress.connect(self.settings_panel.btn_retrace.set_progress)
        self._trace_worker.finished_trace.connect(self._on_trace_finished)
        self._trace_worker.failed.connect(self._on_trace_failed)
        self._trace_worker.start()

    def _on_raster_dirty(self, *_args) -> None:
        obj = self._selected_object()
        if obj is None or not obj.is_raster:
            return
        obj.trace_dirty = True
        self._pending_slice_after_trace = False
        self._trace_queue.clear()
        self.statusBar().showMessage("Settings changed - click Trace Image", 4000)

    def _open_image_editor(self) -> None:
        obj = self._selected_object()
        if obj is None or not obj.is_raster:
            return
        base_rgb     = obj.edited_rgb if obj.edited_rgb is not None else _load_rgb_array(obj.source_path)
        quick_colors = [lyr.hex_color for lyr in obj.raw_layers]
        dlg          = ImageEditorDialog(base_rgb, quick_colors=quick_colors, parent=self)
        if dlg.exec() == ImageEditorDialog.Accepted:
            obj.history.push(obj)
            obj.edited_rgb = dlg.result_rgb()
            obj.trace_dirty = True
            self._refresh_object_sidebar()
            self._rebuild_plate(slice_mode=False, fit=False)
            self.statusBar().showMessage("Image edited - click Trace Image", 4000)

    def _reset_object_image(self) -> None:
        obj = self._selected_object()
        if obj is None or obj.edited_rgb is None:
            return
        obj.history.push(obj)
        obj.edited_rgb = None
        obj.trace_dirty = True
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)
        self.statusBar().showMessage("Image reset - click Trace Image", 4000)

    def _open_vector_editor(self) -> None:
        obj = self._selected_object()
        if obj is None:
            return
        ghost_rgb = None
        if obj.is_raster:
            ghost_rgb = obj.edited_rgb if obj.edited_rgb is not None else _load_rgb_array(obj.source_path)
        dlg = VectorEditorDialog(obj.raw_layers, ghost_rgb=ghost_rgb, parent=self)
        if dlg.exec() == VectorEditorDialog.Accepted:
            edited = dlg.result_layers()
            if edited:
                obj.history.push(obj)
                obj.raw_layers = edited
                self._refresh_object_sidebar()
                self._rebuild_plate(slice_mode=False, fit=False)
                self.printer_panel.append_log(f"Updated vectors on {obj.name} ({len(obj.raw_layers)} layers).")

    def _save_config_section(self, section: str) -> None:
        self.settings_panel.sync_to_settings()
        path = save_config_section(self.settings, section)
        label = "Bed & Scaling" if section == "bed_scaling" else "Pen Height & Speeds"
        self.printer_panel.append_log(f"Saved {label} defaults to {path.name}.")
        self.statusBar().showMessage(f"Saved {label} defaults to {path.name}", 3500)

    def _start_next_queued_trace(self) -> bool:
        while self._trace_queue:
            next_id = self._trace_queue.pop(0)
            nxt = self._find_object(next_id)
            if nxt is not None and nxt.is_raster:
                self._start_trace_worker(nxt, center_on_finish=(not nxt.raw_layers))
                return True
        return False

    def _on_trace_finished(self, obj_id: int, raw_layers: list, cbn_doc: object) -> None:
        obj = self._find_object(obj_id)
        if obj is None:
            self.settings_panel.btn_retrace.reset_idle()
            self._trace_queue.clear()
            self._pending_slice_after_trace = False
            return
        if not raw_layers and obj.raw_layers:
            self.printer_panel.append_log(f"Warning: trace returned 0 layers for {obj.name}; keeping existing layers.")
            self.settings_panel.btn_retrace.reset_idle()
            self._trace_queue.clear()
            self._pending_slice_after_trace = False
            return
        obj.raw_layers  = raw_layers
        obj.cbn_doc     = cbn_doc
        obj.trace_dirty = False
        if obj_id in self._pending_center:
            self._pending_center.discard(obj_id)
            init_object_placement(obj, self.settings)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=len(self.objects) == 1)
        self.printer_panel.append_log(f"Traced: {obj.name} ({len(raw_layers)} layers).")

        if self._start_next_queued_trace():
            return
        QTimer.singleShot(600, self.settings_panel.btn_retrace.reset_idle)
        if self._pending_slice_after_trace:
            self._pending_slice_after_trace = False
            self.slice_current()

    def _on_trace_failed(self, _obj_id: int, err: str) -> None:
        self._trace_queue.clear()
        self._pending_slice_after_trace = False
        self._pending_after_slice = None
        self.settings_panel.btn_retrace.reset_idle()
        self.printer_panel.append_log(f"Trace error (existing layers preserved): {err}")
        QMessageBox.critical(self, "Trace Error", f"Failed to trace file:\n{err}")

    def _on_import_progress(self, pct: int, msg: str) -> None:
        self.import_progress.setVisible(True)
        self.import_progress.setValue(max(0, min(100, int(pct))))
        self.import_progress.setFormat(f"{int(pct)}% - {msg}")
        self.statusBar().showMessage(msg)

    def _on_import_finished(self, obj: BedObject, meta: dict) -> None:
        self.import_progress.setValue(100)
        self.objects.append(obj)
        self.selected_obj_id = obj.object_id
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=len(self.objects) == 1)
        self.import_progress.setVisible(False)
        if meta.get("is_raster"):
            self.printer_panel.append_log(f"Imported {obj.name} (preview ready). Click Trace Image or Slice.")
            self.statusBar().showMessage(f"Imported {obj.name} - click Trace Image", 4500)
        else:
            self.printer_panel.append_log(f"Imported SVG {obj.name} ({meta.get('layers', 0)} layers).")
            self.statusBar().showMessage(f"Imported {obj.name}", 3500)

    def _on_import_failed(self, err: str) -> None:
        self.import_progress.setVisible(False)
        self.import_progress.setValue(0)
        self.printer_panel.append_log(f"Import error: {err}")
        self.statusBar().showMessage(f"Import failed: {err}", 5000)
        QMessageBox.critical(self, "Import Error", f"Failed to load file:\n{err}")

    def load_file(self, path: str) -> None:
        if self._import_worker is not None and self._import_worker.isRunning():
            self.printer_panel.append_log("Import already in progress; please wait.")
            return
        self.settings_panel.sync_to_settings()
        self._cleanup_worker(self._import_worker)
        oid = self._next_obj_id
        self._next_obj_id += 1
        self.import_progress.setVisible(True)
        self.import_progress.setValue(0)
        self.import_progress.setFormat("0% - Starting import...")
        self._import_worker = ImportWorker(oid, path, self.settings, parent=self)
        self._import_worker.progress.connect(self._on_import_progress)
        self._import_worker.finished_import.connect(self._on_import_finished)
        self._import_worker.failed.connect(self._on_import_failed)
        self._import_worker.start()

    def retrace_current(self) -> None:
        self._trace_queue.clear()
        self._pending_slice_after_trace = False
        self.settings_panel.sync_to_settings()
        obj = self._selected_object()
        if obj is None: return
        self._start_trace_worker(obj, center_on_finish=self.settings.auto_center)

    # ---- CBN & Layer Controls ----

    def _on_cbn_palette_changed(self) -> None:
        obj = self._selected_object()
        if obj is None or obj.cbn_doc is None: return
        enabled_map = self.settings_panel.get_cbn_enabled_map()
        for entry in obj.cbn_doc.palette:
            if entry.index in enabled_map:
                entry.enabled = enabled_map[entry.index]
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_cbn_merge(self, src_idx: int) -> None:
        obj = self._selected_object()
        if obj is None or obj.cbn_doc is None: return
        choices = [f"{p.index} - {p.name}" for p in obj.cbn_doc.palette if p.index != src_idx and p.merged_into is None]
        if not choices: return
        choice, ok = QInputDialog.getItem(self, "Merge Colour", f"Merge colour #{src_idx} into:", choices, 0, False)
        if not ok: return
        dst_idx = int(choice.split(" - ", 1)[0])
        for entry in obj.cbn_doc.palette:
            if entry.index == src_idx:
                entry.merged_into = dst_idx
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_cbn_color_edit(self, color_idx: int) -> None:
        obj = self._selected_object()
        if obj is None or obj.cbn_doc is None: return
        entry = next((p for p in obj.cbn_doc.palette if p.index == color_idx), None)
        if entry is None: return
        col = QColorDialog.getColor(QColor(entry.hex_color), self, f"Pick Pen Colour for #{entry.index}")
        if not col.isValid(): return
        entry.hex_color = col.name().upper()
        entry.name      = describe_hex_color(entry.hex_color)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_cbn_add_color(self) -> None:
        obj = self._selected_object()
        if obj is None or obj.cbn_doc is None: return
        col = QColorDialog.getColor(QColor("#E63946"), self, "Add Custom Pen Colour")
        if not col.isValid(): return
        hx       = col.name().upper()
        next_idx = max((p.index for p in obj.cbn_doc.palette), default=0) + 1
        obj.cbn_doc.palette.append(CbnPaletteEntry(index=next_idx, hex_color=hx, name=describe_hex_color(hx)))
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_layer_color_edit(self, orig_idx: int) -> None:
        obj = self._selected_object()
        if obj is None or obj.cbn_doc is not None or not (0 <= orig_idx < len(obj.raw_layers)):
            return
        lyr = obj.raw_layers[orig_idx]
        col = QColorDialog.getColor(QColor(lyr.hex_color), self, f"Pick Pen Colour for {lyr.name}")
        if not col.isValid(): return
        lyr.hex_color = col.name().upper()
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_layer_selected(self, row: int) -> None:
        obj = self._selected_object()
        lyr = obj.raw_layers[row] if (obj is not None and 0 <= row < len(obj.raw_layers)) else None
        self.settings_panel.load_selected_layer_controls(lyr)

    def _on_layer_props_changed(self, row: int, props: dict) -> None:
        obj = self._selected_object()
        if obj is None or not (0 <= row < len(obj.raw_layers)):
            return
        lyr               = obj.raw_layers[row]
        lyr.shading_mode  = props["shading_mode"]
        lyr.spacing_mm    = props["spacing_mm"]
        lyr.angle_deg     = props["angle_deg"]
        lyr.draw_outlines = props["draw_outlines"]
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_layer_merge(self, src_row: int) -> None:
        obj = self._selected_object()
        if obj is None or not (0 <= src_row < len(obj.raw_layers)) or len(obj.raw_layers) < 2:
            return
        choices = [f"{i}: {l.name}" for i, l in enumerate(obj.raw_layers) if i != src_row]
        choice, ok = QInputDialog.getItem(
            self, "Merge Layer", f"Merge '{obj.raw_layers[src_row].name}' into:", choices, 0, False
        )
        if not ok: return
        dst_row = int(choice.split(":", 1)[0])
        src_lyr = obj.raw_layers[src_row]
        dst_lyr = obj.raw_layers[dst_row]
        dst_lyr.outlines.extend(src_lyr.outlines)
        dst_lyr.regions.extend(src_lyr.regions)
        dst_lyr.hatches.extend(src_lyr.hatches)
        obj.raw_layers.pop(src_row)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_auto_bw_toggled(self, enabled: bool) -> None:
        self.settings.auto_bw_mode = enabled
        obj = self._selected_object()
        if obj is not None:
            obj.auto_bw = enabled
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_plot_numbers_toggled(self, enabled: bool) -> None:
        self.settings.plot_region_numbers = enabled
        obj = self._selected_object()
        if obj is not None:
            obj.plot_numbers = enabled
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_object_shading_pattern(self, pattern: str) -> None:
        from src.core.settings import SHADING_CROSS, SHADING_SERPENTINE
        obj = self._selected_object()
        if obj is None: return
        obj.history.push(obj)
        for lyr in obj.raw_layers:
            if not lyr.regions: continue
            if pattern:
                lyr.shading_mode = pattern
            elif self.settings.auto_luminance_density:
                lyr.shading_mode = SHADING_CROSS if lyr.effective_luminance() < 0.22 else SHADING_SERPENTINE
            else:
                lyr.shading_mode = None
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_object_shading_angle(self, angle_deg: float) -> None:
        obj = self._selected_object()
        if obj is None: return
        obj.history.push(obj)
        for lyr in obj.raw_layers:
            if lyr.regions:
                lyr.angle_deg = float(angle_deg)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_preset_layer_states_loaded(self, layer_states: list) -> None:
        from src.core.presets import apply_layer_states
        obj = self._selected_object()
        if obj is None or not obj.raw_layers:
            return
        obj.history.push(obj)
        apply_layer_states(obj.raw_layers, layer_states)
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_add_custom_color_layer(self) -> None:
        obj = self._selected_object()
        if obj is None: return
        col = QColorDialog.getColor(QColor("#E63946"), self, "Add Custom Palette Colour")
        if not col.isValid(): return
        hx   = col.name().upper()
        name, ok = QInputDialog.getText(self, "Custom Colour Name", "Layer name:", text=f"{describe_hex_color(hx)} ({hx})")
        if not ok or not name.strip():
            name = f"{describe_hex_color(hx)} ({hx})"
        add_custom_color_layer(obj.raw_layers, hx, name.strip())
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_layer_split(self, row: int) -> None:
        obj = self._selected_object()
        if obj is None or not (0 <= row < len(obj.raw_layers)): return
        opts = ["Top vs. Bottom (2 sub-layers)", "Left vs. Right (2 sub-layers)", "Top 3 Largest Regions"]
        choice, ok = QInputDialog.getItem(self, "Split Colour Layer", "Split strategy:", opts, 0, False)
        if not ok: return
        mode  = "top_bottom" if choice.startswith("Top vs") else ("left_right" if choice.startswith("Left") else "top_n")
        added = split_layer_into_subcategories(obj.raw_layers, row, mode=mode, top_n=3)
        if added > 0:
            self._refresh_object_sidebar()
            self._rebuild_plate(slice_mode=False, fit=False)

    def _assign_region_new_color(self, obj: BedObject, src_lyr_idx: int, region_id: int) -> None:
        col = QColorDialog.getColor(QColor("#E63946"), self, "New Custom Colour for Region")
        if not col.isValid(): return
        hx = col.name().upper()
        split_region_to_new_layer(obj.raw_layers, src_lyr_idx, region_id, new_hex=hx, new_name=f"{describe_hex_color(hx)} ({hx})")
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    def _on_region_context_menu(self, obj_id: int, lyr_idx: int, region_id: int, global_pos: QPoint) -> None:
        obj = self._find_object(obj_id)
        if obj is None or not (0 <= lyr_idx < len(obj.raw_layers)):
            return
        menu     = QMenu(self)
        sub      = menu.addMenu(f"Assign Region #{region_id} to Colour...")
        act_hide = sub.addAction("0 - Blank / Hide")
        act_hide.triggered.connect(lambda: self._apply_region_reassign(obj, lyr_idx, region_id, -1))

        color_num = 0
        for idx, lyr in enumerate(obj.raw_layers):
            if not lyr.regions and lyr.name.lower().startswith(("neural", "opencv", "shadow", "line art")):
                continue
            color_num += 1
            act = sub.addAction(f"{color_num} - {lyr.name}")
            act.triggered.connect(lambda _c, d=idx: self._apply_region_reassign(obj, lyr_idx, region_id, d))

        sub.addSeparator()
        act_new = sub.addAction("+ New Custom Colour...")
        act_new.triggered.connect(lambda: self._assign_region_new_color(obj, lyr_idx, region_id))

        act_split = menu.addAction("Split Out to New Sub-Category")
        act_split.triggered.connect(lambda: self._apply_region_split(obj, lyr_idx, region_id))

        act_del = menu.addAction("Hide / Delete This Region")
        act_del.triggered.connect(lambda: self._apply_region_reassign(obj, lyr_idx, region_id, -1))
        menu.exec(global_pos)

    def _apply_region_reassign(self, obj: BedObject, src_idx: int, region_id: int, dst_idx: int) -> None:
        if reassign_region(obj.raw_layers, src_idx, region_id, dst_idx):
            self._refresh_object_sidebar()
            self._rebuild_plate(slice_mode=False, fit=False)

    def _apply_region_split(self, obj: BedObject, src_idx: int, region_id: int) -> None:
        if split_region_to_new_layer(obj.raw_layers, src_idx, region_id) >= 0:
            self._refresh_object_sidebar()
            self._rebuild_plate(slice_mode=False, fit=False)

    def _on_cbn_region_clicked(self, obj_id: int, region_id: int) -> None:
        obj = self._find_object(obj_id)
        if obj is None or obj.cbn_doc is None: return
        reg = next((r for r in obj.cbn_doc.regions if r.region_id == region_id), None)
        if reg is None: return
        choices = ["0 - Blank / Unnumbered"] + [
            f"{p.index} - {p.name}" for p in obj.cbn_doc.palette if p.merged_into is None
        ]
        cur_pos = next((i for i, c in enumerate(choices) if c.startswith(f"{reg.color_idx} - ")), 0)
        choice, ok = QInputDialog.getItem(
            self, "Reassign Region Colour", f"Region #{region_id} -> assign to:", choices, cur_pos, False
        )
        if not ok: return
        reg.color_idx = int(choice.split(" - ", 1)[0])
        self._rebuild_plate(slice_mode=False, fit=False)

    def reslice_current(self) -> None:
        """Refresh lightweight Prepare preview when settings or layout change."""
        self.settings_panel.sync_to_settings()
        if self._is_calibration_mode():
            self._generate_calibration(self.calibration_panel.current_test_key())
            return
        self._rebuild_plate(slice_mode=False, fit=False)

    def slice_current(self) -> None:
        """Clip, hatch, merge, and optimize all visible plate objects in a background worker."""
        self.settings_panel.sync_to_settings()
        if self._is_calibration_mode():
            self._generate_calibration(self.calibration_panel.current_test_key())
            return
        if not self.objects: return
        if self._slice_worker is not None and self._slice_worker.isRunning():
            return
        if self.chk_auto_trace_before_slice.isChecked():
            dirty = [o for o in self.objects if o.visible and o.is_raster and (o.trace_dirty or not o.raw_layers)]
            if dirty:
                if self._trace_worker is not None and self._trace_worker.isRunning():
                    return
                self._trace_queue = [o.object_id for o in dirty[1:]]
                self._pending_slice_after_trace = True
                self.printer_panel.append_log(f"Auto-tracing {len(dirty)} object(s) before Slice...")
                self._start_trace_worker(dirty[0], center_on_finish=(not dirty[0].raw_layers))
                return
        self._cleanup_worker(self._slice_worker)
        self.btn_slice.setEnabled(False)
        self.btn_slice.setText("Slicing...")
        self.stats_label.setText("Slicing plate in background...")
        self._slice_worker = SliceWorker(self.objects, self.settings, self)
        self._slice_worker.finished_ok.connect(self._on_slice_done)
        self._slice_worker.failed.connect(self._on_slice_failed)
        self._slice_worker.start()

    def _on_slice_done(self, job, obj_bounds, hits, est) -> None:
        self.btn_slice.setEnabled(True)
        self.btn_slice.setText("Slice")
        self._set_slice_state(True)
        self.slicer_job = job
        lock_map        = {o.object_id: o.locked for o in self.objects}
        self.canvas.set_plate_objects(obj_bounds, self.selected_obj_id, lock_map)
        self.canvas.set_region_hit_polys(hits)
        if not self._is_calibration_mode():
            self.canvas.render_job(self.slicer_job, self.settings, fit=False)
            self.printer_panel.set_estimated_time(est.total_sec)
            enabled_cnt = sum(1 for lyr in job.layers if lyr.enabled)
            self.stats_label.setText(
                f"SLICED: {job.source_path}  |  Est. Time: {format_duration(est.total_sec)}  |  "
                f"Layers: {enabled_cnt}/{len(job.layers)}  |  Draw: {est.draw_mm:.1f} mm  |  Z-Lifts: {est.z_lifts}"
            )
        self.printer_panel.append_log(f"Sliced plate ({len(self.objects)} object(s), clipped & optimized).")
        pending = self._pending_after_slice
        self._pending_after_slice = None
        if pending is not None:
            action, payload = pending
            if action == "plot" and payload is not None:
                self.start_plot(payload[0], payload[1])
            elif action == "export":
                self.export_gcode_dialog()

    def _on_slice_failed(self, err: str) -> None:
        self._pending_after_slice = None
        self.btn_slice.setEnabled(True)
        self.btn_slice.setText("Slice")
        self.stats_label.setText(f"Slice failed: {err}")
        self.printer_panel.append_log(f"Slice error: {err}")

    def apply_layer_changes(self) -> None:
        obj = self._selected_object()
        if obj is None or not obj.raw_layers: return
        order = self.settings_panel.get_layer_order_and_enabled()
        if not order: return
        obj.history.push(obj)
        reordered: List[ColourLayer] = []
        for orig_idx, enabled, shading_enabled in order:
            if 0 <= orig_idx < len(obj.raw_layers):
                lyr                 = obj.raw_layers[orig_idx]
                lyr.enabled         = enabled
                lyr.shading_enabled = shading_enabled
                reordered.append(lyr)
        if len(reordered) != len(obj.raw_layers):
            return
        obj.raw_layers = reordered
        self._refresh_object_sidebar()
        self._rebuild_plate(slice_mode=False, fit=False)

    # ---- Stats & Export ----

    def _update_stats(self) -> None:
        job = self._active_job()
        if job is None:
            self.stats_label.setText("No objects on plate.")
            self.printer_panel.set_estimated_time(0.0)
            return
        if not self._is_calibration_mode() and not self.is_sliced:
            enabled_cnt = sum(1 for lyr in job.layers if lyr.enabled)
            self.stats_label.setText(
                f"PREPARE: {job.source_path}  |  Objects: {len(self.objects)}  |  "
                f"Layers: {enabled_cnt}/{len(job.layers)}  |  Click 'Slice' to clip & hatch"
            )
            self.printer_panel.set_estimated_time(0.0)
            return

        gcode = generate_gcode(job, self.settings, include_skirt=not self._is_calibration_mode())
        est   = estimate_gcode_time(gcode, self.settings)
        self.printer_panel.set_estimated_time(est.total_sec)
        enabled_cnt = sum(1 for lyr in job.layers if lyr.enabled)
        self.stats_label.setText(
            f"SLICED: {job.source_path}  |  Est. Time: {format_duration(est.total_sec)}  |  "
            f"Layers: {enabled_cnt}/{len(job.layers)}  |  Draw: {est.draw_mm:.1f} mm  |  Z-Lifts: {est.z_lifts}"
        )

    def _request_slice_then(self, action: str, payload: Optional[tuple] = None) -> bool:
        """Queue a post-slice action and start SliceWorker if plate is unsliced; return True if deferred."""
        if self._is_calibration_mode() or self.is_sliced or not self.objects:
            return False
        self._pending_after_slice = (action, payload)
        if self._slice_worker is not None and self._slice_worker.isRunning():
            return True
        self.slice_current()
        return True

    def export_gcode_dialog(self) -> None:
        if not self._is_calibration_mode() and not self.objects:
            QMessageBox.information(self, "Export G-code", "Add an object or open Calibration first.")
            return
        if self._request_slice_then("export"):
            self.printer_panel.append_log("Slicing plate before exporting G-code...")
            return
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Export G-code", "Add an object or open Calibration first.")
            return
        default_name = "plate_plot.gcode" if not job.source_path.startswith("calibration:") else job.source_path.replace(":", "_") + ".gcode"
        out_path, _  = QFileDialog.getSaveFileName(self, "Export Marlin G-code", str(Path.home() / "Desktop" / default_name), "G-code (*.gcode)")
        if not out_path: return
        self.settings_panel.sync_to_settings()
        lines = generate_gcode(job, self.settings, include_skirt=not self._is_calibration_mode())
        Path(out_path).write_text("\n".join(lines) + "\n", encoding="ascii")
        self.printer_panel.append_log(f"Exported {len(lines)} G-code lines to {out_path}")

    def export_svg_dialog(self) -> None:
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Export SVG", "Add an object first.")
            return
        default_name = "plate_traced.svg"
        out_path, _  = QFileDialog.getSaveFileName(self, "Export Traced SVG", str(Path.home() / "Desktop" / default_name), "SVG (*.svg)")
        if not out_path: return
        self.settings_panel.sync_to_settings()
        export_job_to_svg(job, self.settings, out_path, include_white_bg=True)
        self.printer_panel.append_log(f"Exported SVG to {out_path}")

    def export_png_dialog(self) -> None:
        job = self._active_job()
        if job is None:
            QMessageBox.information(self, "Export Preview PNG", "Add an object first.")
            return
        default_name = "plate_preview.png"
        out_path, _  = QFileDialog.getSaveFileName(self, "Export Preview PNG", str(Path.home() / "Desktop" / default_name), "PNG Image (*.png)")
        if not out_path: return
        self.settings_panel.sync_to_settings()
        export_job_to_png(job, self.settings, out_path, size_px=2000, crop_to_artwork=True)
        self.printer_panel.append_log(f"Exported Preview PNG to {out_path}")
        self.statusBar().showMessage(f"Exported Preview PNG: {Path(out_path).name}", 3500)

    # ---- Streaming ----

    def _cleanup_streamer(self) -> None:
        if self.streamer is not None:
            if self.streamer.isRunning():
                self.streamer.request_cancel()
                self.streamer.wait(1500)
            self.streamer.deleteLater()
            self.streamer = None

    def _launch_streamer(
        self,
        port: str,
        baud: int,
        gcode_lines: List[str],
        z_draw_mm: float,
        z_travel_mm: float,
        feed_z: int,
        line_offset: int = 0,
        preamble_len: int = 0,
        mode: str = "usb_stream",
        sd_filename: str = "PLOT01.GCO",
        skip_upload: bool = False,
    ) -> None:
        self._cleanup_streamer()
        self.error_banner.setVisible(False)
        self.streamer = GCodeStreamer(
            port=port,
            baud_rate=baud,
            gcode_lines=list(gcode_lines),
            z_draw_mm=z_draw_mm,
            z_travel_mm=z_travel_mm,
            feed_z=feed_z,
            checkpoint_mgr=self.checkpoint_mgr,
            line_offset=line_offset,
            preamble_len=preamble_len,
            mode="usb_stream",
            sd_filename=sd_filename,
            skip_upload=skip_upload,
            parent=self,
        )
        self.streamer.progress_changed.connect(self.printer_panel.set_progress)
        self.streamer.log_message.connect(self.printer_panel.append_log)
        self.streamer.state_changed.connect(self._on_streamer_state_changed)
        self.streamer.initial_z_pause.connect(self._show_initial_z_dialog)
        self.streamer.pen_swap_pause.connect(self._show_pen_swap_dialog)
        self.streamer.failed.connect(self._on_plot_failed)
        self.streamer.start()

    def start_plot(self, port: str, baud: int) -> None:
        if self.streamer is not None and self.streamer.isRunning():
            return
        if not self._is_calibration_mode() and not self.objects:
            self.show_error_banner("Add an object or open Calibration before plotting.", allow_resume=False)
            return
        if self._request_slice_then("plot", (port, baud)):
            self.printer_panel.append_log("Slicing plate before starting plot...")
            return
        job = self._active_job()
        if job is None:
            self.show_error_banner("Add an object or open Calibration before plotting.", allow_resume=False)
            return
        self.settings_panel.sync_to_settings()
        gcode_lines = generate_gcode(job, self.settings, include_skirt=not self._is_calibration_mode())
        src_name    = Path(job.source_path).name if job.source_path else "plate_job.gcode"
        self.printer_panel.append_log(
            f"Starting plot '{src_name}' ({len(gcode_lines)} G-code lines) on {port} @ {baud}."
        )
        self.checkpoint_mgr.start_job(
            src_name,
            gcode_lines,
            z_draw_mm=self.settings.z_draw_mm,
            z_travel_mm=self.settings.z_travel_mm,
            feed_z=self.settings.feed_z,
        )
        self._launch_streamer(
            port, baud, gcode_lines, self.settings.z_draw_mm, self.settings.z_travel_mm, self.settings.feed_z
        )

    # TODO: SD card workflow disabled for now
    # def start_sd_print(self, port: str, baud: int) -> None:
    #     ...
    # def refresh_sd_files(self, port: str, baud: int) -> None:
    #     ...
    # def _on_sd_files_ready(self, files: list) -> None:
    #     ...
    # def _on_sd_list_failed(self, err: str) -> None:
    #     ...
    # def start_existing_sd_print(self, port: str, baud: int, sd_filename: str) -> None:
    #     ...
    # def _on_sd_detached(self, msg: str) -> None:
    #     ...

    def resume_interrupted_plot(self, port: str, baud: int, confirm_z: bool = False) -> None:
        if self.streamer is not None and self.streamer.isRunning():
            return
        loaded = self.checkpoint_mgr.load_interrupted()
        if loaded is None:
            self.show_error_banner("No interrupted plot checkpoint found to resume.", allow_resume=False)
            return
        cp, orig_lines = loaded
        resume_lines, resume_idx = build_resume_gcode(cp, orig_lines, confirm_z=confirm_z)
        preamble_len = len(resume_lines) - len(
            [ln for ln in orig_lines[resume_idx:] if ln.strip() != ";;PLOTTER_INITIAL_Z_PAUSE;;"]
        )
        self.printer_panel.append_log(
            f"Resuming {cp.source_name} from line {resume_idx} / {cp.total_lines} ({cp.percent_complete:.1f}%)..."
        )
        self.checkpoint_mgr.checkpoint.status = "running"
        self.checkpoint_mgr.flush_now()
        self._launch_streamer(
            port,
            baud,
            resume_lines,
            cp.pen_down_z,
            cp.pen_up_z,
            int(cp.feed_z),
            line_offset=resume_idx,
            preamble_len=max(0, preamble_len),
        )

    def show_error_banner(self, message: str, allow_resume: bool = True) -> None:
        """Display non-modal in-window alert without stealing OS window focus."""
        self.error_banner_label.setText(message)
        has_cp = allow_resume and (self.checkpoint_mgr.load_interrupted() is not None)
        self.btn_banner_resume.setVisible(has_cp)
        self.error_banner.setVisible(True)

    def _on_plot_failed(self, err: str) -> None:
        self.printer_panel.append_log(f"Printer Error: {err}")
        self._refresh_resume_ui()
        self.show_error_banner(f"Printer Error: {err}", allow_resume=True)

    def _on_banner_resume_clicked(self) -> None:
        port = self.printer_panel.selected_port()
        baud = self.printer_panel.selected_baud()
        if port:
            self.resume_interrupted_plot(port, baud, self.printer_panel.chk_confirm_z.isChecked())

    def _refresh_resume_ui(self) -> None:
        loaded = self.checkpoint_mgr.load_interrupted()
        self.printer_panel.set_resumable_checkpoint(loaded[0] if loaded is not None else None)

    def _on_streamer_state_changed(self, state: str) -> None:
        self.printer_panel.set_state(state)
        self.canvas.set_plotting_active(state in ("running", "paused"))
        if state in ("idle", "finished", "error"):
            self._refresh_resume_ui()

    def _show_initial_z_dialog(self, current_z: float) -> None:
        if self.streamer is None: return
        first_color = "#111111"
        first_name  = "First Pen"
        job         = self._active_job()
        if job:
            first_lyr = next((l for l in job.layers if l.enabled), None)
            if first_lyr is not None:
                first_color = first_lyr.hex_color
                first_name  = first_lyr.name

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
        if self.streamer is None: return
        dlg = PenSwapDialog(
            title="Pen Swap Required",
            message=(
                f"Layer complete. Head parked at ({self.settings.swap_park_x:.0f}, "
                f"{self.settings.swap_park_y:.0f}).\n"
                f"Load next pen: {layer_name} ({hex_color}).\n"
                "Test or adjust Z_DRAW if needed, then click Continue Plotting or Resume."
            ),
            hex_color=hex_color,
            current_z_draw=current_z,
            z_travel=self.settings.z_travel_mm,
            on_test_z=self.streamer.send_test_z,
            parent=self,
        )
        self._active_swap_dlg = dlg

        def _on_accept() -> None:
            if self.streamer is not None:
                new_z = dlg.selected_z_draw()
                self.settings_panel.set_z_draw(new_z)
                self.streamer.continue_from_modal(new_z)
            self._active_swap_dlg = None

        def _on_reject() -> None:
            if self.streamer is not None and self._active_swap_dlg is dlg:
                self.streamer.request_cancel()
            self._active_swap_dlg = None

        dlg.accepted.connect(_on_accept)
        dlg.rejected.connect(_on_reject)
        dlg.show()

    def _pause_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_pause()

    def _resume_plot(self) -> None:
        dlg = getattr(self, "_active_swap_dlg", None)
        if dlg is not None:
            self._active_swap_dlg = None
            new_z = dlg.selected_z_draw()
            self.settings_panel.set_z_draw(new_z)
            dlg.close()
            if self.streamer and self.streamer.isRunning():
                self.streamer.continue_from_modal(new_z)
            return
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_resume()

    def _cancel_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.request_cancel()

    def _estop_plot(self) -> None:
        if self.streamer and self.streamer.isRunning():
            self.streamer.emergency_stop()

    def check_for_updates(self, manual: bool = True) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self._manual_update_check = manual
        if manual:
            self.statusBar().showMessage("Checking for updates...")
        self._update_worker = UpdateCheckWorker(parent=self)
        self._update_worker.update_available.connect(self._on_update_available)
        self._update_worker.up_to_date.connect(self._on_up_to_date)
        self._update_worker.check_failed.connect(self._on_update_check_failed)
        self._update_worker.start()

    def _on_update_available(self, release_info: ReleaseInfo) -> None:
        self._update_worker = None
        if not self._manual_update_check:
            if release_info.version == self.settings.update_skipped_version:
                return
        is_plotting = self.streamer is not None and self.streamer.isRunning()
        dlg = UpdateDialog(release_info, is_plotting=is_plotting, parent=self)
        dlg.skip_version_requested.connect(self._on_skip_update_version)
        dlg.restart_requested.connect(self._on_update_restart_requested)
        dlg.exec()

    def _on_up_to_date(self, current_version: str) -> None:
        self._update_worker = None
        if self._manual_update_check:
            self.statusBar().showMessage(
                f"PlotterSlicer v{current_version} is up to date.", 5000
            )

    def _on_update_check_failed(self, error_msg: str) -> None:
        self._update_worker = None
        if self._manual_update_check:
            self.statusBar().showMessage(
                f"Update check failed: {error_msg}", 6000
            )

    def _on_skip_update_version(self, version_str: str) -> None:
        self.settings.update_skipped_version = version_str
        save_config_section(self.settings, "updates")

    def _on_update_startup_toggled(self, checked: bool) -> None:
        self.settings.update_check_on_startup = checked
        save_config_section(self.settings, "updates")

    def _on_update_restart_requested(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event) -> None:
        if self.streamer is not None and self.streamer.isRunning():
            self.streamer.request_cancel()
            self.streamer.wait(2000)
        self._cleanup_worker(self._import_worker)
        self._cleanup_worker(self._trace_worker)
        self._cleanup_worker(self._slice_worker)
        self._cleanup_worker(self._update_worker)
        self._import_worker = None
        self._trace_worker  = None
        self._slice_worker  = None
        self._update_worker = None
        self.streamer      = None
        super().closeEvent(event)
