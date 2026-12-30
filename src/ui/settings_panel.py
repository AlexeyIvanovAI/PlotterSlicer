# @author Alexey Ivanov
"""OrcaSlicer-style left sidebar with Global and Objects tabs, Bed Scaling, and ProgressButton."""

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.config_store import (
    delete_tracing_preset,
    export_tracing_preset_file,
    import_tracing_preset_file,
    is_builtin_preset,
    load_tracing_presets,
    save_tracing_preset,
)
from src.core.plate import BedObject
from src.core.presets import apply_preset_dict, extract_layer_states, extract_preset_dict
from src.core.settings import (
    CBN_MODE_COLOURING_PAGE,
    CBN_MODE_MULTI_PEN,
    SHADING_CROSS,
    SHADING_SERPENTINE,
    SHADING_SOLID,
    SHADING_SQUIGGLE,
    SHADING_STANDARD,
    ColourLayer,
    PlotterSettings,
)
from src.slicer.gcode_dialects import DEFAULT_DIALECT_REGISTRY
from src.slicer.patterns import DEFAULT_PATTERN_REGISTRY
from src.ui.trace_worker import ProgressButton
from src.ui.widgets import LabeledSliderSpinBox


def _swatch_icon(hex_color: str) -> QIcon:
    pix = QPixmap(16, 16)
    col = QColor(hex_color)
    pix.fill(col if col.isValid() else QColor("#000000"))
    return QIcon(pix)


def _wrap_scroll(widgets: List[QWidget]) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    container = QWidget()
    root      = QVBoxLayout(container)
    root.setSpacing(10)
    for w in widgets:
        root.addWidget(w)
    root.addStretch(1)
    area.setWidget(container)
    return area


class SettingsPanel(QWidget):
    """OrcaSlicer-style sidebar split into Global and Objects tabs."""

    settings_changed           = Signal()
    sidebar_width_changed      = Signal(int)
    retrace_requested          = Signal()
    raster_settings_changed    = Signal()
    preset_applied             = Signal(str)
    layers_changed             = Signal()
    cbn_palette_changed        = Signal()
    cbn_merge_requested        = Signal(int)
    cbn_color_edit_requested   = Signal(int)
    cbn_add_color_requested    = Signal()
    layer_color_edit_requested = Signal(int)
    layer_props_changed        = Signal(int, dict)
    layer_merge_requested      = Signal(int)
    layer_selected             = Signal(int)
    preset_layer_states_loaded = Signal(list)

    add_object_requested        = Signal()
    delete_object_requested     = Signal()
    lock_object_toggled         = Signal(bool)
    lock_boundary_toggled       = Signal(bool)
    auto_center_image_requested = Signal()
    auto_center_bound_requested = Signal()
    object_selected             = Signal(int)
    object_visibility_changed   = Signal(int, bool)
    object_transform_edited     = Signal(float, float, float)
    edit_image_requested        = Signal()
    edit_vectors_requested      = Signal()
    reset_image_requested       = Signal()
    save_bed_settings_requested = Signal()
    save_pen_settings_requested = Signal()
    auto_bw_toggled             = Signal(bool)
    plot_numbers_toggled        = Signal(bool)
    add_custom_color_requested     = Signal()
    layer_split_requested          = Signal(int)
    object_shading_pattern_changed = Signal(str)
    object_shading_angle_changed   = Signal(float)
    check_updates_requested        = Signal()
    update_startup_toggled         = Signal(bool)

    def __init__(self, settings: PlotterSettings, parent=None):
        super().__init__(parent)
        self._settings          = settings
        self._updating_layers   = False
        self._updating_objs     = False
        self._active_layers_ref: List[ColourLayer] = []
        self._debounce_timer  = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(150)
        self._debounce_timer.timeout.connect(self._on_changed)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        global_tab = _wrap_scroll([
            self._build_bed_group(),
            self._build_motion_group(),
            self._build_hatch_group(),
            self._build_updates_group(),
        ])
        objects_tab = _wrap_scroll([
            self._build_objects_group(),
            self._build_raster_group(),
            self._build_cbn_group(),
            self._build_layers_group(),
        ])
        self._tab_areas: List[QScrollArea] = [global_tab, objects_tab]
        self.tabs.addTab(global_tab, "Global")
        self.tabs.addTab(objects_tab, "Objects")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs)
        self._on_tab_changed(self.tabs.currentIndex())
        if "default" in self._tracing_presets:
            self.apply_preset_by_name("default")

    def preferred_width_for_tab(self, idx: int) -> int:
        """Compute a compact sidebar width that fits the active tab without horizontal scrolling."""
        if not (0 <= idx < len(self._tab_areas)):
            return 340
        inner = self._tab_areas[idx].widget()
        hint_w = inner.sizeHint().width() if inner is not None else 320
        return max(310, min(460, hint_w + 30))

    def _on_tab_changed(self, idx: int) -> None:
        w = self.preferred_width_for_tab(idx)
        self.setMinimumWidth(w)
        self.setMaximumWidth(w)
        self.sidebar_width_changed.emit(w)

    # ---- Global Tab Groups ----

    def _build_bed_group(self) -> QGroupBox:
        box  = QGroupBox("Bed & Scaling")
        vbox = QVBoxLayout(box)
        form = QFormLayout()

        self.bed_w       = self._dspin(50.0, 500.0, 10.0, 1, self._settings.bed_width_mm)
        self.bed_h       = self._dspin(50.0, 500.0, 10.0, 1, self._settings.bed_height_mm)
        self.print_w     = self._dspin(10.0, 500.0, 5.0, 1, self._settings.print_width_mm)
        self.print_h     = self._dspin(10.0, 500.0, 5.0, 1, self._settings.print_height_mm)
        self.curve_steps = self._ispin(1, 32, self._settings.curve_steps)

        form.addRow("Bed Width (mm):", self.bed_w)
        form.addRow("Bed Height (mm):", self.bed_h)
        form.addRow("Print Width (mm):", self.print_w)
        form.addRow("Print Height (mm):", self.print_h)
        form.addRow("Curve Steps:", self.curve_steps)
        vbox.addLayout(form)

        lock_row = QHBoxLayout()
        self.chk_lock_img = QCheckBox("Lock Image")
        self.chk_lock_img.setChecked(self._settings.lock_image)
        self.chk_lock_img.toggled.connect(self.lock_object_toggled.emit)
        self.chk_lock_bnd = QCheckBox("Lock Boundary")
        self.chk_lock_bnd.setChecked(self._settings.lock_boundary)
        self.chk_lock_bnd.toggled.connect(self.lock_boundary_toggled.emit)
        lock_row.addWidget(self.chk_lock_img)
        lock_row.addWidget(self.chk_lock_bnd)
        vbox.addLayout(lock_row)

        center_row = QHBoxLayout()
        btn_center_img = QPushButton("Auto-Center Image")
        btn_center_img.clicked.connect(self.auto_center_image_requested.emit)
        btn_center_bnd = QPushButton("Auto-Center Boundary")
        btn_center_bnd.clicked.connect(self.auto_center_bound_requested.emit)
        center_row.addWidget(btn_center_img)
        center_row.addWidget(btn_center_bnd)
        vbox.addLayout(center_row)

        self.chk_auto_center = QCheckBox("Auto-Center on Load")
        self.chk_auto_center.setChecked(self._settings.auto_center)
        self.chk_auto_center.toggled.connect(self.sync_to_settings)
        vbox.addWidget(self.chk_auto_center)

        self.chk_skirt = QCheckBox("Draw skirt boundary")
        self.chk_skirt.setChecked(self._settings.enable_skirt)
        self.chk_skirt.toggled.connect(self._on_changed)
        vbox.addWidget(self.chk_skirt)

        self.chk_optimize = QCheckBox("Optimize path order")
        self.chk_optimize.setChecked(self._settings.optimize_paths)
        self.chk_optimize.toggled.connect(self._on_changed)
        vbox.addWidget(self.chk_optimize)

        self.chk_opengl = QCheckBox("Hardware GPU Viewport (OpenGL)")
        self.chk_opengl.setChecked(self._settings.use_opengl_viewport)
        self.chk_opengl.toggled.connect(self._on_changed)
        vbox.addWidget(self.chk_opengl)

        btn_save_bed = QPushButton("Save Bed Settings")
        btn_save_bed.clicked.connect(self._on_save_bed_clicked)
        vbox.addWidget(btn_save_bed)
        return box

    def _build_motion_group(self) -> QGroupBox:
        box  = QGroupBox("Pen Height, Speeds & Plotter Profile")
        form = QFormLayout(box)

        self.dialect_combo = QComboBox()
        for d in DEFAULT_DIALECT_REGISTRY.list_dialects():
            self.dialect_combo.addItem(d.display_name, d.dialect_id)
        self._select_combo_data(self.dialect_combo, self._settings.gcode_dialect)
        self.dialect_combo.currentIndexChanged.connect(self._on_changed)

        self.z_draw      = self._dspin(-2.0, 20.0, 0.1, 2, self._settings.z_draw_mm)
        self.z_travel    = self._dspin(1.0, 50.0, 0.5, 2, self._settings.z_travel_mm)
        self.pen_tip     = self._dspin(0.15, 1.20, 0.05, 2, self._settings.pen_tip_mm)
        self.feed_draw   = self._ispin(100, 12000, self._settings.feed_draw, step=100)
        self.feed_travel = self._ispin(100, 15000, self._settings.feed_travel, step=100)
        self.feed_z      = self._ispin(50, 3000, self._settings.feed_z, step=50)

        self.chk_auto_home        = QCheckBox("Auto Home (G28 / $H)")
        self.chk_disable_steppers = QCheckBox("Disable Steppers at End (M84)")
        self.chk_pen_pause        = QCheckBox("Pen Change Pause (Host)")
        self.chk_pen_pause.setToolTip("Pause between distinct pen colours on the host streamer (no M0/M600)")
        self.chk_dwell            = QCheckBox("Dwell After Pen Drop")
        self.chk_auto_home.setChecked(self._settings.gcode_auto_home)
        self.chk_disable_steppers.setChecked(self._settings.gcode_disable_steppers)
        self.chk_pen_pause.setChecked(self._settings.gcode_pen_change_pause)
        self.chk_dwell.setChecked(self._settings.gcode_dwell_enabled)
        for chk in (self.chk_auto_home, self.chk_disable_steppers, self.chk_pen_pause, self.chk_dwell):
            chk.toggled.connect(self.sync_to_settings)

        form.addRow("Plotter Profile:", self.dialect_combo)
        form.addRow("Z_DRAW (mm):", self.z_draw)
        form.addRow("Z_TRAVEL (mm):", self.z_travel)
        form.addRow("Pen Tip (mm):", self.pen_tip)
        form.addRow("Draw Speed (F):", self.feed_draw)
        form.addRow("Travel Speed (F):", self.feed_travel)
        form.addRow("Z Speed (F):", self.feed_z)
        form.addRow(self.chk_auto_home)
        form.addRow(self.chk_disable_steppers)
        form.addRow(self.chk_pen_pause)
        form.addRow(self.chk_dwell)

        btn_save_pen = QPushButton("Save Pen Settings")
        btn_save_pen.clicked.connect(self._on_save_pen_clicked)
        form.addRow(btn_save_pen)
        return box

    def _build_hatch_group(self) -> QGroupBox:
        box  = QGroupBox("Shading & Hatching")
        form = QFormLayout(box)

        self.chk_hatch = QCheckBox("Enable shading fill")
        self.chk_hatch.setChecked(self._settings.hatch_enabled)
        self.chk_hatch.toggled.connect(self._on_changed)

        self.shading_combo = QComboBox()
        for pat in DEFAULT_PATTERN_REGISTRY.list_patterns():
            self.shading_combo.addItem(pat.display_name, pat.pattern_id)
        self._select_combo_data(self.shading_combo, self._settings.shading_mode)
        self.shading_combo.currentIndexChanged.connect(self._on_changed)

        self.hatch_spacing  = self._dspin(0.3, 10.0, 0.1, 2, self._settings.hatch_spacing_mm)
        self.hatch_angle    = self._dspin(0.0, 180.0, 15.0, 1, self._settings.hatch_angle_deg)
        self.shading_inset  = self._dspin(0.0, 3.0, 0.1, 2, self._settings.shading_inset_mm)
        self.chk_vary_angle = QCheckBox("Vary angle by region")
        self.chk_vary_angle.setChecked(self._settings.vary_angle_by_region)
        self.chk_vary_angle.toggled.connect(self._on_changed)

        form.addRow(self.chk_hatch)
        form.addRow("Shading Mode:", self.shading_combo)
        form.addRow("Spacing (mm):", self.hatch_spacing)
        form.addRow("Angle (deg):", self.hatch_angle)
        form.addRow("Shading Inset (mm):", self.shading_inset)
        form.addRow(self.chk_vary_angle)
        return box

    def _build_updates_group(self) -> QGroupBox:
        box = QGroupBox("Updates")
        form = QFormLayout(box)

        self.chk_update_startup = QCheckBox("Check for updates on startup")
        self.chk_update_startup.setChecked(self._settings.update_check_on_startup)
        self.chk_update_startup.toggled.connect(self._on_update_startup_toggled)

        self.btn_check_updates = QPushButton("Check for Updates...")
        self.btn_check_updates.clicked.connect(self.check_updates_requested.emit)

        form.addRow(self.chk_update_startup)
        form.addRow(self.btn_check_updates)
        return box

    def _on_update_startup_toggled(self, checked: bool) -> None:
        self._settings.update_check_on_startup = checked
        self.update_startup_toggled.emit(checked)

    # ---- Objects Tab Groups ----

    def _build_objects_group(self) -> QGroupBox:
        box  = QGroupBox("Plate Objects")
        vbox = QVBoxLayout(box)

        self.objects_list = QListWidget()
        self.objects_list.setMaximumHeight(125)
        self.objects_list.itemSelectionChanged.connect(self._on_object_row_selected)
        self.objects_list.itemChanged.connect(self._on_object_item_changed)
        vbox.addWidget(self.objects_list)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("+ Add File")
        btn_add.clicked.connect(self.add_object_requested.emit)
        btn_lock = QPushButton("Lock")
        btn_lock.clicked.connect(self._toggle_selected_obj_lock)
        btn_del = QPushButton("Delete")
        btn_del.clicked.connect(self.delete_object_requested.emit)
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_lock)
        btn_row.addWidget(btn_del)
        vbox.addLayout(btn_row)

        img_row = QHBoxLayout()
        self.btn_edit_img  = QPushButton("Edit Image...")
        self.btn_edit_vec  = QPushButton("Edit Vectors...")
        self.btn_reset_img = QPushButton("Reset Image")
        self.btn_edit_img.setEnabled(False)
        self.btn_edit_vec.setEnabled(False)
        self.btn_reset_img.setEnabled(False)
        self.btn_edit_img.clicked.connect(self.edit_image_requested.emit)
        self.btn_edit_vec.clicked.connect(self.edit_vectors_requested.emit)
        self.btn_reset_img.clicked.connect(self.reset_image_requested.emit)
        img_row.addWidget(self.btn_edit_img)
        img_row.addWidget(self.btn_edit_vec)
        img_row.addWidget(self.btn_reset_img)
        vbox.addLayout(img_row)

        form = QFormLayout()
        self.obj_x_spin     = self._dspin(-200.0, 400.0, 2.0, 1, 100.0, emit=False)
        self.obj_y_spin     = self._dspin(-200.0, 400.0, 2.0, 1, 100.0, emit=False)
        self.obj_scale_spin = self._dspin(0.01, 20.0, 0.05, 3, 1.0, emit=False)
        self.obj_x_spin.valueChanged.connect(self._on_obj_transform_spin)
        self.obj_y_spin.valueChanged.connect(self._on_obj_transform_spin)
        self.obj_scale_spin.valueChanged.connect(self._on_obj_transform_spin)
        form.addRow("Center X (mm):", self.obj_x_spin)
        form.addRow("Center Y (mm):", self.obj_y_spin)
        form.addRow("Scale:", self.obj_scale_spin)
        vbox.addLayout(form)
        return box

    def _build_raster_group(self) -> QGroupBox:
        box  = QGroupBox("Raster Vectorizer (Selected Object)")
        vbox = QVBoxLayout(box)

        self._tracing_presets = load_tracing_presets()
        self.preset_combo = QComboBox()
        self._refresh_preset_combo(select_name="default")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_combo_changed)
        vbox.addWidget(self.preset_combo)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(4)
        self.btn_apply_preset = QPushButton("Apply")
        self.btn_apply_preset.clicked.connect(self._on_apply_preset_clicked)
        self.btn_save_preset = QPushButton("Save...")
        self.btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        self.btn_import_preset = QPushButton("Import...")
        self.btn_import_preset.clicked.connect(self._on_import_preset_clicked)
        self.btn_export_preset = QPushButton("Export...")
        self.btn_export_preset.clicked.connect(self._on_export_preset_clicked)
        self.btn_del_preset = QPushButton("Del")
        self.btn_del_preset.clicked.connect(self._on_delete_preset_clicked)
        for btn in (
            self.btn_apply_preset, self.btn_save_preset,
            self.btn_import_preset, self.btn_export_preset, self.btn_del_preset,
        ):
            preset_row.addWidget(btn)
        vbox.addLayout(preset_row)

        self.chk_remove_bg        = QCheckBox("Remove Background (Subject Only)")
        self.chk_pass_neural      = QCheckBox("Neural Ink (ONNX)")
        self.chk_pass_opencv      = QCheckBox("OpenCV Ink (Fine Details)")
        self.chk_pass_shadows     = QCheckBox("Brightness Cutoff (Bold Shadows)")
        self.chk_pass_color       = QCheckBox("Colour Regions (Shading)")
        self.chk_pass_cbn         = QCheckBox("Colour-by-Number Labels (1-X)")
        self.chk_pass_photo       = QCheckBox("Photo Engraving (Cross-Hatch)")
        self.chk_pass_flow        = QCheckBox("Flow-Field Strokes (Van Gogh)")
        self.chk_pass_wave        = QCheckBox("Wave Scanlines (Edge-Locked)")
        self.chk_pass_spiral      = QCheckBox("Spiral Halftone (Dual-Ripple)")
        self.chk_pass_topo        = QCheckBox("Topo Contours (Iso-Levels)")
        self.chk_photo_detail     = QCheckBox("Photo Detail Lines (XDoG)")
        self.chk_auto_lum_density = QCheckBox("Auto Luminance Density")
        self.chk_force_blacks     = QCheckBox("Force Solid Blacks")

        self.chk_remove_bg.setChecked(self._settings.remove_background)
        self.chk_pass_neural.setChecked(self._settings.pass_neural_ink)
        self.chk_pass_opencv.setChecked(self._settings.pass_opencv_ink)
        self.chk_pass_shadows.setChecked(self._settings.pass_brightness_shadows)
        self.chk_pass_color.setChecked(self._settings.pass_color_regions)
        self.chk_pass_cbn.setChecked(self._settings.pass_cbn_labels)
        self.chk_pass_photo.setChecked(self._settings.pass_photo_engraving)
        self.chk_pass_flow.setChecked(self._settings.pass_flow_field_strokes)
        self.chk_pass_wave.setChecked(self._settings.pass_wave_scanlines)
        self.chk_pass_spiral.setChecked(self._settings.pass_spiral_halftone)
        self.chk_pass_topo.setChecked(self._settings.pass_topo_contours)
        self.chk_photo_detail.setChecked(self._settings.photo_detail_lines)
        self.chk_auto_lum_density.setChecked(self._settings.auto_luminance_density)
        self.chk_force_blacks.setChecked(self._settings.force_solid_blacks)
        self.chk_pass_photo.toggled.connect(self._on_photo_or_bw_toggled)

        for chk in (
            self.chk_remove_bg, self.chk_pass_neural, self.chk_pass_opencv,
            self.chk_pass_shadows, self.chk_pass_color, self.chk_pass_cbn,
            self.chk_pass_photo, self.chk_pass_flow, self.chk_pass_wave,
            self.chk_pass_spiral, self.chk_pass_topo, self.chk_photo_detail,
            self.chk_auto_lum_density, self.chk_force_blacks,
        ):
            vbox.addWidget(chk)

        form = QFormLayout()
        self.bg_cutoff       = self._dspin(0.05, 0.95, 0.05, 2, self._settings.bg_subject_cutoff, emit=False)
        self.photo_levels    = self._ispin(2, 6, self._settings.photo_levels, emit=False)
        self.black_cutoff    = LabeledSliderSpinBox(15, 110, self._settings.black_fill_cutoff, decimals=0, step=1)
        self.ink_protect     = LabeledSliderSpinBox(0, 8, self._settings.ink_protect_margin_px, decimals=0, step=1, suffix=" px")
        self.flow_length     = LabeledSliderSpinBox(4, 60, self._settings.flow_stroke_length_px, decimals=0, step=1, suffix=" px")
        self.flow_smooth     = LabeledSliderSpinBox(0.5, 12.0, self._settings.flow_smoothness, decimals=1, step=0.5)
        self.flow_density    = LabeledSliderSpinBox(0.05, 0.85, self._settings.flow_density_threshold, decimals=2, step=0.05)
        self.wave_spacing    = LabeledSliderSpinBox(3, 24, self._settings.wave_spacing_px, decimals=0, step=1, suffix=" px")
        self.wave_amp        = LabeledSliderSpinBox(0.5, 10.0, self._settings.wave_amplitude_px, decimals=1, step=0.5, suffix=" px")
        self.wave_edge_lock  = LabeledSliderSpinBox(0.0, 1.0, self._settings.wave_edge_lock, decimals=2, step=0.05)
        self.spiral_spacing  = LabeledSliderSpinBox(2.5, 18.0, self._settings.spiral_spacing_px, decimals=1, step=0.5, suffix=" px")
        self.spiral_amp      = LabeledSliderSpinBox(0.5, 8.0, self._settings.spiral_amplitude_px, decimals=1, step=0.5, suffix=" px")
        self.topo_levels     = LabeledSliderSpinBox(3, 20, self._settings.topo_levels, decimals=0, step=1)
        self.topo_smooth     = LabeledSliderSpinBox(0.5, 10.0, self._settings.topo_smoothness, decimals=1, step=0.5)
        self.chk_art_clahe   = QCheckBox("Art CLAHE Contrast")
        self.chk_art_clahe.setChecked(self._settings.art_clahe_enabled)
        self.art_shadow_lift = LabeledSliderSpinBox(0.0, 0.50, self._settings.art_shadow_lift, decimals=2, step=0.02)
        self.art_unsharp     = LabeledSliderSpinBox(0.0, 1.50, self._settings.art_unsharp_amount, decimals=2, step=0.05)
        self.art_r_spin      = self._dspin(0.0, 1.50, 0.05, 3, self._settings.art_r_weight, emit=False)
        self.art_g_spin      = self._dspin(0.0, 1.50, 0.05, 3, self._settings.art_g_weight, emit=False)
        self.art_b_spin      = self._dspin(0.0, 1.50, 0.05, 3, self._settings.art_b_weight, emit=False)
        for sp in (self.art_r_spin, self.art_g_spin, self.art_b_spin):
            sp.setMaximumWidth(62)
        self.bright_suppress = LabeledSliderSpinBox(0.0, 1.0, self._settings.bright_line_suppression, decimals=2, step=0.05)
        self.line_sens       = LabeledSliderSpinBox(1, 15, self._settings.line_art_sensitivity, decimals=0, step=1)
        self.line_tex_clean  = LabeledSliderSpinBox(0, 10, self._settings.line_art_texture_cleanup, decimals=0, step=1)
        self.potrace_turd    = self._ispin(0, 250, self._settings.potrace_turdsize, step=5, emit=False)
        self.potrace_alpha   = self._dspin(0.0, 1.34, 0.1, 2, self._settings.potrace_alphamax, emit=False)
        self.raster_colors   = LabeledSliderSpinBox(1, 12, self._settings.raster_max_colors, decimals=0, step=1)
        self.chroma_weight   = self._dspin(0.5, 3.0, 0.1, 1, self._settings.colour_chroma_weight, emit=False)
        self.white_cutoff    = self._ispin(150, 255, self._settings.raster_white_threshold, step=5, emit=False)
        self.raster_smooth   = LabeledSliderSpinBox(1, 10, self._settings.raster_smoothing, decimals=0, step=1)
        self.raster_min_area = self._dspin(10.0, 1000.0, 10.0, 0, self._settings.raster_min_area_px, emit=False)
        self.raster_eps      = self._dspin(0.3, 10.0, 0.2, 2, self._settings.raster_simplify_eps, emit=False)

        self.chk_ignore_white = QCheckBox("Skip White / Highlights")
        self.chk_ignore_white.setChecked(self._settings.raster_ignore_white)

        self.btn_retrace = ProgressButton("Trace Image")
        self.btn_retrace.clicked.connect(self._on_retrace)

        self._connect_raster_dirty_signals()

        form.addRow("Subject Cutoff:", self.bg_cutoff)
        form.addRow("Photo Levels:", self.photo_levels)
        form.addRow("Deep Black Cutoff:", self.black_cutoff)
        form.addRow("Ink Protect:", self.ink_protect)
        form.addRow("Flow Length:", self.flow_length)
        form.addRow("Flow Smooth:", self.flow_smooth)
        form.addRow("Flow Threshold:", self.flow_density)
        form.addRow("Wave Spacing:", self.wave_spacing)
        form.addRow("Wave Amp:", self.wave_amp)
        form.addRow("Wave Edge Lock:", self.wave_edge_lock)
        form.addRow("Spiral Spacing:", self.spiral_spacing)
        form.addRow("Spiral Amp:", self.spiral_amp)
        form.addRow("Topo Levels:", self.topo_levels)
        form.addRow("Topo Smooth:", self.topo_smooth)
        form.addRow(self.chk_art_clahe)
        form.addRow("Shadow Lift:", self.art_shadow_lift)
        form.addRow("Unsharp Edge:", self.art_unsharp)
        rgb_row = QHBoxLayout()
        rgb_row.addWidget(QLabel("R:"))
        rgb_row.addWidget(self.art_r_spin)
        rgb_row.addWidget(QLabel("G:"))
        rgb_row.addWidget(self.art_g_spin)
        rgb_row.addWidget(QLabel("B:"))
        rgb_row.addWidget(self.art_b_spin)
        form.addRow("RGB Weights:", rgb_row)
        form.addRow("Bright Suppress:", self.bright_suppress)
        form.addRow("Threshold / Sens:", self.line_sens)
        form.addRow("Texture Cleanup:", self.line_tex_clean)
        form.addRow("Speckle (turdsize):", self.potrace_turd)
        form.addRow("Smooth (alphamax):", self.potrace_alpha)
        form.addRow("Max Colours:", self.raster_colors)
        form.addRow("Chroma Weight:", self.chroma_weight)
        form.addRow("White Cutoff:", self.white_cutoff)
        form.addRow("Smoothing:", self.raster_smooth)
        form.addRow("Min Region Area:", self.raster_min_area)
        form.addRow("Simplify (px):", self.raster_eps)
        form.addRow(self.chk_ignore_white)
        vbox.addLayout(form)
        vbox.addWidget(self.btn_retrace)
        return box

    def _build_cbn_group(self) -> QGroupBox:
        self.cbn_box = QGroupBox("Colour-by-Number (1 to X)")
        vbox         = QVBoxLayout(self.cbn_box)
        form         = QFormLayout()

        self.cbn_auto_chk = QCheckBox("Auto-recommend X colours")
        self.cbn_auto_chk.setChecked(self._settings.cbn_auto_colors)
        self.cbn_auto_chk.toggled.connect(self._on_cbn_auto_toggled)

        self.cbn_count_spin = self._ispin(2, 12, self._settings.cbn_color_count, emit=False)
        self.cbn_count_spin.setEnabled(not self._settings.cbn_auto_colors)

        self.cbn_mode_combo = QComboBox()
        self.cbn_mode_combo.addItem("Colouring Page (Outlines + Numbers)", CBN_MODE_COLOURING_PAGE)
        self.cbn_mode_combo.addItem("Multi-Pen Plot (Shaded Layers)", CBN_MODE_MULTI_PEN)
        self.cbn_mode_combo.currentIndexChanged.connect(self._on_changed)

        self.cbn_legend_chk = QCheckBox("Include bottom legend")
        self.cbn_legend_chk.setChecked(self._settings.cbn_include_legend)
        self.cbn_legend_chk.toggled.connect(self._on_changed)

        form.addRow(self.cbn_auto_chk)
        form.addRow("Colours (X):", self.cbn_count_spin)
        form.addRow("CBN Plot Mode:", self.cbn_mode_combo)
        form.addRow(self.cbn_legend_chk)
        vbox.addLayout(form)

        self.cbn_palette_list = QListWidget()
        self.cbn_palette_list.setMaximumHeight(130)
        self.cbn_palette_list.itemChanged.connect(self._on_cbn_item_changed)
        self.cbn_palette_list.itemDoubleClicked.connect(self._on_cbn_item_double_clicked)
        vbox.addWidget(self.cbn_palette_list)

        cbn_btns  = QHBoxLayout()
        btn_add   = QPushButton("+ Add Colour")
        btn_add.clicked.connect(self.cbn_add_color_requested.emit)
        btn_merge = QPushButton("Merge Selected...")
        btn_merge.clicked.connect(self._on_cbn_merge_clicked)
        cbn_btns.addWidget(btn_add)
        cbn_btns.addWidget(btn_merge)
        vbox.addLayout(cbn_btns)

        self.cbn_box.setVisible(False)
        return self.cbn_box

    def _build_layers_group(self) -> QGroupBox:
        box  = QGroupBox("Colour Layers (Selected Object)")
        vbox = QVBoxLayout(box)

        self.chk_auto_bw = QCheckBox("Auto Black & White (Single Pen)")
        self.chk_auto_bw.setChecked(self._settings.auto_bw_mode)
        self.chk_auto_bw.toggled.connect(self._on_photo_or_bw_toggled)
        self.chk_auto_bw.toggled.connect(self.auto_bw_toggled.emit)
        vbox.addWidget(self.chk_auto_bw)

        shade_form = QFormLayout()
        self.density_slider = LabeledSliderSpinBox(
            0.30, 3.00, self._settings.shading_density_scale, decimals=2, step=0.05, suffix="x"
        )
        self.density_slider.value_committed.connect(self._on_slider_committed)
        shade_form.addRow("Density:", self.density_slider)

        self.gamma_slider = LabeledSliderSpinBox(
            0.60, 2.00, self._settings.tonal_gamma, decimals=2, step=0.05
        )
        self.gamma_slider.value_committed.connect(self._on_slider_committed)
        shade_form.addRow("Gamma:", self.gamma_slider)

        self.dark_slider = LabeledSliderSpinBox(
            0.25, 1.50, self._settings.dark_fill_spacing_mm, decimals=2, step=0.05, suffix=" mm"
        )
        self.dark_slider.value_committed.connect(self._on_slider_committed)
        shade_form.addRow("Dark Fill:", self.dark_slider)
        vbox.addLayout(shade_form)

        pat_row = QHBoxLayout()
        self.obj_pattern_combo = QComboBox()
        self.obj_pattern_combo.addItem("Auto (By Darkness)", "")
        for pat in DEFAULT_PATTERN_REGISTRY.list_patterns():
            self.obj_pattern_combo.addItem(pat.display_name, pat.pattern_id)
        self.obj_pattern_combo.currentIndexChanged.connect(self._on_obj_pattern_changed)

        self.obj_angle_spin = self._dspin(0.0, 180.0, 15.0, 0, self._settings.hatch_angle_deg, emit=False)
        self.obj_angle_spin.setSuffix(" deg")
        self.obj_angle_spin.setMaximumWidth(78)
        self.obj_angle_spin.valueChanged.connect(self._on_obj_angle_changed)
        pat_row.addWidget(self.obj_pattern_combo, stretch=1)
        pat_row.addWidget(self.obj_angle_spin)
        vbox.addLayout(pat_row)

        self.chk_plot_numbers = QCheckBox("Plot Numbers (Colouring Page)")
        self.chk_plot_numbers.setChecked(self._settings.plot_region_numbers)
        self.chk_plot_numbers.toggled.connect(self.plot_numbers_toggled.emit)
        vbox.addWidget(self.chk_plot_numbers)

        self.layer_list = QListWidget()
        self.layer_list.setMaximumHeight(145)
        self.layer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.layer_list.itemChanged.connect(self._on_layer_item_changed)
        self.layer_list.itemDoubleClicked.connect(self._on_layer_item_double_clicked)
        self.layer_list.currentRowChanged.connect(self._on_layer_row_changed)
        vbox.addWidget(self.layer_list)

        row       = QHBoxLayout()
        btn_up    = QPushButton("Up")
        btn_down  = QPushButton("Down")
        btn_shade = QPushButton("Toggle Shade")
        btn_up.clicked.connect(lambda: self._move_layer(-1))
        btn_down.clicked.connect(lambda: self._move_layer(1))
        btn_shade.clicked.connect(self._toggle_selected_layer_shading)
        row.addWidget(btn_up)
        row.addWidget(btn_down)
        row.addWidget(btn_shade)
        vbox.addLayout(row)

        btn_add_col = QPushButton("+ Add Custom Colour")
        btn_add_col.clicked.connect(self.add_custom_color_requested.emit)
        vbox.addWidget(btn_add_col)

        # Compact Selected Layer Controls bar
        self.layer_ctrl_box = QGroupBox("Selected Layer Controls")
        ctrl_v              = QVBoxLayout(self.layer_ctrl_box)
        top_row             = QHBoxLayout()
        self.btn_layer_swatch = QPushButton("Pick Colour")
        self.btn_layer_swatch.clicked.connect(self._on_swatch_btn_clicked)
        self.btn_layer_merge  = QPushButton("Merge Into...")
        self.btn_layer_merge.clicked.connect(self._on_layer_merge_clicked)
        self.btn_layer_split  = QPushButton("Split Layer...")
        self.btn_layer_split.clicked.connect(self._on_layer_split_clicked)
        top_row.addWidget(self.btn_layer_swatch)
        top_row.addWidget(self.btn_layer_merge)
        top_row.addWidget(self.btn_layer_split)
        ctrl_v.addLayout(top_row)

        cform = QFormLayout()
        self.layer_fill_combo = QComboBox()
        self.layer_fill_combo.addItem("Global Default", "")
        for pat in DEFAULT_PATTERN_REGISTRY.list_patterns():
            self.layer_fill_combo.addItem(pat.display_name, pat.pattern_id)
        self.layer_fill_combo.currentIndexChanged.connect(self._on_layer_ctrl_edited)

        self.layer_spacing_spin = self._dspin(0.0, 10.0, 0.1, 2, 0.0, emit=False)
        self.layer_spacing_spin.setSpecialValueText("Global")
        self.layer_spacing_spin.valueChanged.connect(self._on_layer_ctrl_edited)

        self.layer_angle_spin = self._dspin(0.0, 180.0, 15.0, 1, 45.0, emit=False)
        self.layer_angle_spin.valueChanged.connect(self._on_layer_ctrl_edited)

        self.chk_layer_border = QCheckBox("Draw Border")
        self.chk_layer_border.toggled.connect(self._on_layer_ctrl_edited)

        cform.addRow("Fill Mode:", self.layer_fill_combo)
        cform.addRow("Spacing (mm):", self.layer_spacing_spin)
        cform.addRow("Angle (deg):", self.layer_angle_spin)
        cform.addRow(self.chk_layer_border)
        ctrl_v.addLayout(cform)
        self.layer_ctrl_box.setEnabled(False)
        vbox.addWidget(self.layer_ctrl_box)
        return box

    # ---- Widget Helpers ----

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _dspin(
        self, mn: float, mx: float, step: float, dec: int, val: float, emit: bool = True
    ) -> QDoubleSpinBox:
        sb = QDoubleSpinBox()
        sb.setKeyboardTracking(False)
        sb.setRange(mn, mx)
        sb.setSingleStep(step)
        sb.setDecimals(dec)
        sb.setValue(val)
        if emit: sb.valueChanged.connect(self._schedule_changed)
        return sb

    def _ispin(
        self, mn: int, mx: int, val: int, step: int = 1, emit: bool = True
    ) -> QSpinBox:
        sb = QSpinBox()
        sb.setKeyboardTracking(False)
        sb.setRange(mn, mx)
        sb.setSingleStep(step)
        sb.setValue(val)
        if emit: sb.valueChanged.connect(self._schedule_changed)
        return sb

    # ---- Sync & Population ----

    def sync_to_settings(self) -> PlotterSettings:
        """Write current UI widget values back into the PlotterSettings object."""
        s = self._settings
        s.bed_width_mm             = self.bed_w.value()
        s.bed_height_mm            = self.bed_h.value()
        s.print_width_mm           = self.print_w.value()
        s.print_height_mm          = self.print_h.value()
        s.curve_steps              = self.curve_steps.value()
        s.auto_center              = self.chk_auto_center.isChecked()
        s.enable_skirt             = self.chk_skirt.isChecked()
        s.optimize_paths           = self.chk_optimize.isChecked()
        s.use_opengl_viewport      = self.chk_opengl.isChecked()
        s.update_check_on_startup  = self.chk_update_startup.isChecked()
        s.gcode_dialect            = str(self.dialect_combo.currentData())
        s.gcode_auto_home          = self.chk_auto_home.isChecked()
        s.gcode_disable_steppers   = self.chk_disable_steppers.isChecked()
        s.gcode_pen_change_pause   = self.chk_pen_pause.isChecked()
        s.gcode_dwell_enabled      = self.chk_dwell.isChecked()
        s.z_draw_mm                = self.z_draw.value()
        s.z_travel_mm              = self.z_travel.value()
        s.pen_tip_mm               = self.pen_tip.value()
        s.feed_draw                = self.feed_draw.value()
        s.feed_travel              = self.feed_travel.value()
        s.feed_z                   = self.feed_z.value()
        s.hatch_enabled            = self.chk_hatch.isChecked()
        s.shading_mode             = str(self.shading_combo.currentData())
        s.hatch_spacing_mm         = self.hatch_spacing.value()
        s.hatch_angle_deg          = self.hatch_angle.value()
        s.shading_inset_mm         = self.shading_inset.value()
        s.shading_density_scale    = self.density_slider.value()
        s.tonal_gamma              = self.gamma_slider.value()
        s.dark_fill_spacing_mm     = self.dark_slider.value()
        s.vary_angle_by_region     = self.chk_vary_angle.isChecked()
        s.cross_hatch              = s.shading_mode == SHADING_CROSS
        s.pass_neural_ink          = self.chk_pass_neural.isChecked()
        s.pass_opencv_ink          = self.chk_pass_opencv.isChecked()
        s.pass_brightness_shadows  = self.chk_pass_shadows.isChecked()
        s.pass_color_regions       = self.chk_pass_color.isChecked()
        s.pass_cbn_labels          = self.chk_pass_cbn.isChecked()
        s.pass_photo_engraving     = self.chk_pass_photo.isChecked()
        s.pass_flow_field_strokes  = self.chk_pass_flow.isChecked()
        s.pass_wave_scanlines      = self.chk_pass_wave.isChecked()
        s.pass_spiral_halftone     = self.chk_pass_spiral.isChecked()
        s.pass_topo_contours       = self.chk_pass_topo.isChecked()
        s.remove_background        = self.chk_remove_bg.isChecked()
        s.bg_subject_cutoff        = self.bg_cutoff.value()
        s.photo_levels             = self.photo_levels.value()
        s.photo_detail_lines       = self.chk_photo_detail.isChecked()
        s.bright_line_suppression  = self.bright_suppress.value()
        s.auto_luminance_density   = self.chk_auto_lum_density.isChecked()
        s.force_solid_blacks       = self.chk_force_blacks.isChecked()
        s.black_fill_cutoff        = self.black_cutoff.int_value()
        s.ink_protect_margin_px    = self.ink_protect.int_value()
        s.flow_stroke_length_px    = self.flow_length.int_value()
        s.flow_smoothness          = self.flow_smooth.value()
        s.flow_density_threshold   = self.flow_density.value()
        s.wave_spacing_px          = self.wave_spacing.int_value()
        s.wave_amplitude_px        = self.wave_amp.value()
        s.wave_edge_lock           = self.wave_edge_lock.value()
        s.spiral_spacing_px        = self.spiral_spacing.value()
        s.spiral_amplitude_px      = self.spiral_amp.value()
        s.topo_levels              = self.topo_levels.int_value()
        s.topo_smoothness          = self.topo_smooth.value()
        s.art_clahe_enabled        = self.chk_art_clahe.isChecked()
        s.art_shadow_lift          = self.art_shadow_lift.value()
        s.art_unsharp_amount       = self.art_unsharp.value()
        s.art_r_weight             = self.art_r_spin.value()
        s.art_g_weight             = self.art_g_spin.value()
        s.art_b_weight             = self.art_b_spin.value()
        s.potrace_turdsize         = self.potrace_turd.value()
        s.potrace_alphamax         = self.potrace_alpha.value()
        s.line_art_sensitivity     = self.line_sens.int_value()
        s.line_art_texture_cleanup = self.line_tex_clean.int_value()
        s.raster_max_colors        = self.raster_colors.int_value()
        s.colour_chroma_weight     = self.chroma_weight.value()
        s.raster_white_threshold   = self.white_cutoff.value()
        s.raster_smoothing         = self.raster_smooth.int_value()
        s.raster_min_area_px       = self.raster_min_area.value()
        s.raster_simplify_eps      = self.raster_eps.value()
        s.raster_ignore_white      = self.chk_ignore_white.isChecked()
        s.cbn_auto_colors          = self.cbn_auto_chk.isChecked()
        s.cbn_color_count          = self.cbn_count_spin.value()
        s.cbn_plot_mode            = str(self.cbn_mode_combo.currentData())
        s.cbn_include_legend       = self.cbn_legend_chk.isChecked()
        return s

    def populate_objects(self, objects: List[BedObject], selected_id: Optional[int]) -> None:
        self._updating_objs = True
        self.objects_list.blockSignals(True)
        try:
            self.objects_list.clear()
            sel_row = -1
            for row, obj in enumerate(objects):
                lock_tag = " [Locked]" if obj.locked else ""
                item     = QListWidgetItem(f"{obj.name}{lock_tag}")
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if obj.visible else Qt.Unchecked)
                item.setData(Qt.UserRole, obj.object_id)
                self.objects_list.addItem(item)
                if obj.object_id == selected_id:
                    sel_row = row
            if sel_row >= 0:
                self.objects_list.setCurrentRow(sel_row)
        finally:
            self.objects_list.blockSignals(False)
            self._updating_objs = False

    def set_object_transform_readout(self, obj: Optional[BedObject]) -> None:
        self._updating_objs = True
        self.btn_edit_img.setEnabled(obj is not None and obj.is_raster)
        self.btn_edit_vec.setEnabled(obj is not None)
        self.btn_reset_img.setEnabled(obj is not None and obj.edited_rgb is not None)
        if obj is not None:
            for w in (self.obj_x_spin, self.obj_y_spin, self.obj_scale_spin, self.chk_lock_img, self.chk_auto_bw, self.chk_plot_numbers):
                w.blockSignals(True)
            self.obj_x_spin.setValue(obj.center_x_mm)
            self.obj_y_spin.setValue(obj.center_y_mm)
            self.obj_scale_spin.setValue(obj.scale)
            self.chk_lock_img.setChecked(obj.locked)
            self.chk_auto_bw.setChecked(obj.auto_bw)
            self.chk_plot_numbers.setChecked(obj.plot_numbers)
            for w in (self.obj_x_spin, self.obj_y_spin, self.obj_scale_spin, self.chk_lock_img, self.chk_auto_bw, self.chk_plot_numbers):
                w.blockSignals(False)
        self._updating_objs = False

    def populate_cbn_palette(self, palette) -> None:
        self._updating_layers = True
        self.cbn_palette_list.blockSignals(True)
        self.cbn_count_spin.blockSignals(True)
        try:
            self.cbn_palette_list.clear()
            for entry in palette:
                suffix = f" -> #{entry.merged_into}" if entry.merged_into else ""
                item   = QListWidgetItem(_swatch_icon(entry.hex_color), f"{entry.index} - {entry.name} ({entry.hex_color}){suffix}")
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if entry.enabled else Qt.Unchecked)
                item.setData(Qt.UserRole, entry.index)
                self.cbn_palette_list.addItem(item)
            self.cbn_count_spin.setValue(max(2, len(palette)))
        finally:
            self.cbn_count_spin.blockSignals(False)
            self.cbn_palette_list.blockSignals(False)
            self._updating_layers = False

    def get_cbn_enabled_map(self) -> dict:
        out = {}
        for row in range(self.cbn_palette_list.count()):
            item = self.cbn_palette_list.item(row)
            out[int(item.data(Qt.UserRole))] = item.checkState() == Qt.Checked
        return out

    def set_boundary_size(self, bw: float, bh: float) -> None:
        self.print_w.blockSignals(True)
        self.print_h.blockSignals(True)
        self.print_w.setValue(bw)
        self.print_h.setValue(bh)
        self.print_w.blockSignals(False)
        self.print_h.blockSignals(False)

    def set_z_draw(self, z_val: float) -> None:
        self.z_draw.blockSignals(True)
        self.z_draw.setValue(z_val)
        self.z_draw.blockSignals(False)
        self._settings.z_draw_mm = z_val

    def _add_layer_list_item(self, idx: int, layer: ColourLayer, color_num: int) -> None:
        prefix    = f"#{color_num} " if layer.regions else ""
        count     = len(layer.outlines) + len(layer.regions)
        shade_tag = "shaded" if (layer.shading_enabled and layer.regions) else "outline"
        lum_tag   = layer.darkness_tag()
        item      = QListWidgetItem(_swatch_icon(layer.hex_color), f"{prefix}{layer.name} [{lum_tag} | {shade_tag}] ({count})")
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if layer.enabled else Qt.Unchecked)
        item.setData(Qt.UserRole, idx)
        item.setData(Qt.UserRole + 1, layer.shading_enabled)
        self.layer_list.addItem(item)

    def populate_layers(self, layers: List[ColourLayer], select_row: int = -1) -> None:
        self._active_layers_ref = list(layers)
        self._updating_layers = True
        self.layer_list.blockSignals(True)
        try:
            prev_row  = self.layer_list.currentRow()
            self.layer_list.clear()
            color_num = 0
            for idx, layer in enumerate(layers):
                if layer.regions:
                    color_num += 1
                self._add_layer_list_item(idx, layer, color_num)
            target = select_row if 0 <= select_row < len(layers) else (prev_row if 0 <= prev_row < len(layers) else (0 if layers else -1))
            if target >= 0:
                self.layer_list.setCurrentRow(target)
        finally:
            self.layer_list.blockSignals(False)
            self._updating_layers = False
        self.load_selected_layer_controls(layers[target] if target >= 0 else None)

    def load_selected_layer_controls(self, layer: Optional[ColourLayer]) -> None:
        self._updating_layers = True
        ctrls = (self.layer_fill_combo, self.layer_spacing_spin, self.layer_angle_spin, self.chk_layer_border)
        for w in ctrls:
            w.blockSignals(True)
        try:
            self.layer_ctrl_box.setEnabled(layer is not None)
            if layer is not None:
                self.btn_layer_swatch.setIcon(_swatch_icon(layer.hex_color))
                self.btn_layer_swatch.setText(layer.hex_color)
                self._select_combo_data(self.layer_fill_combo, layer.shading_mode or "")
                self.layer_spacing_spin.setValue(layer.spacing_mm if layer.spacing_mm is not None else 0.0)
                self.layer_angle_spin.setValue(layer.angle_deg if layer.angle_deg is not None else self._settings.hatch_angle_deg)
                self.chk_layer_border.setChecked(layer.draw_outlines)
        finally:
            for w in ctrls:
                w.blockSignals(False)
            self._updating_layers = False

    def get_layer_order_and_enabled(self) -> List[tuple]:
        out = []
        for row in range(self.layer_list.count()):
            item = self.layer_list.item(row)
            out.append((int(item.data(Qt.UserRole)), item.checkState() == Qt.Checked, bool(item.data(Qt.UserRole + 1))))
        return out

    # ---- Event Slots ----

    def _on_object_row_selected(self) -> None:
        if self._updating_objs: return
        item = self.objects_list.currentItem()
        if item is not None:
            self.object_selected.emit(int(item.data(Qt.UserRole)))

    def _on_object_item_changed(self, item: QListWidgetItem) -> None:
        if not self._updating_objs:
            self.object_visibility_changed.emit(int(item.data(Qt.UserRole)), item.checkState() == Qt.Checked)

    def _toggle_selected_obj_lock(self) -> None:
        self.chk_lock_img.setChecked(not self.chk_lock_img.isChecked())

    def _on_obj_transform_spin(self) -> None:
        if not self._updating_objs:
            self.object_transform_edited.emit(self.obj_x_spin.value(), self.obj_y_spin.value(), self.obj_scale_spin.value())

    def _on_cbn_auto_toggled(self, checked: bool) -> None:
        self.cbn_count_spin.setEnabled(not checked)

    def _on_cbn_item_changed(self, _item: QListWidgetItem) -> None:
        if not self._updating_layers:
            self.cbn_palette_changed.emit()

    def _on_cbn_item_double_clicked(self, item: QListWidgetItem) -> None:
        self.cbn_color_edit_requested.emit(int(item.data(Qt.UserRole)))

    def _on_layer_item_double_clicked(self, item: QListWidgetItem) -> None:
        self.layer_color_edit_requested.emit(int(item.data(Qt.UserRole)))

    def _on_layer_row_changed(self, row: int) -> None:
        if not self._updating_layers and row >= 0:
            self.layer_selected.emit(row)

    def _on_swatch_btn_clicked(self) -> None:
        row = self.layer_list.currentRow()
        if row >= 0:
            self.layer_color_edit_requested.emit(row)

    def _on_layer_merge_clicked(self) -> None:
        row = self.layer_list.currentRow()
        if row >= 0:
            self.layer_merge_requested.emit(row)

    def _on_layer_split_clicked(self) -> None:
        row = self.layer_list.currentRow()
        if row >= 0:
            self.layer_split_requested.emit(row)

    def _on_layer_ctrl_edited(self) -> None:
        if self._updating_layers: return
        row = self.layer_list.currentRow()
        if row < 0: return
        mode_val = str(self.layer_fill_combo.currentData())
        sp_val   = self.layer_spacing_spin.value()
        props    = {
            "shading_mode":  mode_val if mode_val else None,
            "spacing_mm":    sp_val if sp_val > 0.0 else None,
            "angle_deg":     self.layer_angle_spin.value(),
            "draw_outlines": self.chk_layer_border.isChecked(),
        }
        self.layer_props_changed.emit(row, props)

    def _on_cbn_merge_clicked(self) -> None:
        item = self.cbn_palette_list.currentItem()
        if item is not None:
            self.cbn_merge_requested.emit(int(item.data(Qt.UserRole)))

    def _toggle_selected_layer_shading(self) -> None:
        row = self.layer_list.currentRow()
        if row < 0: return
        item = self.layer_list.item(row)
        self._updating_layers = True
        item.setData(Qt.UserRole + 1, not bool(item.data(Qt.UserRole + 1)))
        self._updating_layers = False
        self.layers_changed.emit()

    def _move_layer(self, delta: int) -> None:
        row     = self.layer_list.currentRow()
        new_row = row + delta
        if row < 0 or not (0 <= new_row < self.layer_list.count()): return
        self._updating_layers = True
        item = self.layer_list.takeItem(row)
        self.layer_list.insertItem(new_row, item)
        self.layer_list.setCurrentRow(new_row)
        self._updating_layers = False
        self.layers_changed.emit()

    def _on_layer_item_changed(self, _item: QListWidgetItem) -> None:
        if not self._updating_layers:
            self.layers_changed.emit()

    def _on_changed(self) -> None:
        self.sync_to_settings()
        self.settings_changed.emit()

    def _on_retrace(self) -> None:
        self.sync_to_settings()
        self.retrace_requested.emit()

    def _on_save_bed_clicked(self) -> None:
        self.sync_to_settings()
        self.save_bed_settings_requested.emit()

    def _on_save_pen_clicked(self) -> None:
        self.sync_to_settings()
        self.save_pen_settings_requested.emit()

    def _schedule_changed(self) -> None:
        self._debounce_timer.start()

    def _on_slider_committed(self) -> None:
        self.sync_to_settings()
        self.settings_changed.emit()

    def _on_obj_pattern_changed(self) -> None:
        if self._updating_layers: return
        self.object_shading_pattern_changed.emit(str(self.obj_pattern_combo.currentData()))

    def _on_obj_angle_changed(self, angle_deg: float) -> None:
        if self._updating_layers: return
        self.object_shading_angle_changed.emit(float(angle_deg))

    def _on_photo_or_bw_toggled(self, checked: bool) -> None:
        if checked:
            self.chk_auto_lum_density.setChecked(True)
            self.chk_force_blacks.setChecked(True)
            if self.chk_pass_photo.isChecked() and self.bright_suppress.value() == 0.0:
                self.bright_suppress.setValue(0.75)
        self.sync_to_settings()

    def _refresh_preset_combo(self, select_name: str = "") -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for name in self._tracing_presets:
            self.preset_combo.addItem(name, name)
        if select_name:
            idx = self.preset_combo.findData(select_name)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    def _preset_widgets(self) -> tuple:
        return (
            self.chk_remove_bg, self.chk_pass_neural, self.chk_pass_opencv,
            self.chk_pass_shadows, self.chk_pass_color, self.chk_pass_cbn,
            self.chk_pass_photo, self.chk_pass_flow, self.chk_pass_wave,
            self.chk_pass_spiral, self.chk_pass_topo, self.chk_photo_detail,
            self.chk_auto_lum_density, self.chk_force_blacks, self.chk_ignore_white,
            self.chk_auto_bw, self.chk_plot_numbers, self.bg_cutoff, self.photo_levels,
            self.black_cutoff, self.ink_protect, self.flow_length, self.flow_smooth,
            self.flow_density, self.wave_spacing, self.wave_amp, self.wave_edge_lock,
            self.spiral_spacing, self.spiral_amp, self.topo_levels, self.topo_smooth,
            self.chk_art_clahe, self.art_shadow_lift, self.art_unsharp,
            self.art_r_spin, self.art_g_spin, self.art_b_spin,
            self.bright_suppress, self.line_sens,
            self.line_tex_clean, self.potrace_turd, self.potrace_alpha,
            self.raster_colors, self.chroma_weight, self.white_cutoff,
            self.raster_smooth, self.raster_min_area, self.raster_eps,
            self.density_slider, self.gamma_slider, self.dark_slider,
            self.obj_pattern_combo, self.obj_angle_spin,
        )

    def _push_preset_to_widgets(self, pattern: str, angle_deg: float) -> None:
        s = self._settings
        self.chk_remove_bg.setChecked(bool(s.remove_background))
        self.chk_pass_neural.setChecked(bool(s.pass_neural_ink))
        self.chk_pass_opencv.setChecked(bool(s.pass_opencv_ink))
        self.chk_pass_shadows.setChecked(bool(s.pass_brightness_shadows))
        self.chk_pass_color.setChecked(bool(s.pass_color_regions))
        self.chk_pass_cbn.setChecked(bool(s.pass_cbn_labels))
        self.chk_pass_photo.setChecked(bool(s.pass_photo_engraving))
        self.chk_pass_flow.setChecked(bool(s.pass_flow_field_strokes))
        self.chk_pass_wave.setChecked(bool(s.pass_wave_scanlines))
        self.chk_pass_spiral.setChecked(bool(s.pass_spiral_halftone))
        self.chk_pass_topo.setChecked(bool(s.pass_topo_contours))
        self.chk_photo_detail.setChecked(bool(s.photo_detail_lines))
        self.chk_auto_lum_density.setChecked(bool(s.auto_luminance_density))
        self.chk_force_blacks.setChecked(bool(s.force_solid_blacks))
        self.chk_ignore_white.setChecked(bool(s.raster_ignore_white))
        self.chk_auto_bw.setChecked(bool(s.auto_bw_mode))
        self.chk_plot_numbers.setChecked(bool(s.plot_region_numbers))
        self.bg_cutoff.setValue(float(s.bg_subject_cutoff))
        self.photo_levels.setValue(int(s.photo_levels))
        self.black_cutoff.setValue(int(s.black_fill_cutoff))
        self.ink_protect.setValue(int(s.ink_protect_margin_px))
        self.flow_length.setValue(int(s.flow_stroke_length_px))
        self.flow_smooth.setValue(float(s.flow_smoothness))
        self.flow_density.setValue(float(s.flow_density_threshold))
        self.wave_spacing.setValue(int(s.wave_spacing_px))
        self.wave_amp.setValue(float(s.wave_amplitude_px))
        self.wave_edge_lock.setValue(float(s.wave_edge_lock))
        self.spiral_spacing.setValue(float(s.spiral_spacing_px))
        self.spiral_amp.setValue(float(s.spiral_amplitude_px))
        self.topo_levels.setValue(int(s.topo_levels))
        self.topo_smooth.setValue(float(s.topo_smoothness))
        self.chk_art_clahe.setChecked(bool(s.art_clahe_enabled))
        self.art_shadow_lift.setValue(float(s.art_shadow_lift))
        self.art_unsharp.setValue(float(s.art_unsharp_amount))
        self.art_r_spin.setValue(float(s.art_r_weight))
        self.art_g_spin.setValue(float(s.art_g_weight))
        self.art_b_spin.setValue(float(s.art_b_weight))
        self.bright_suppress.setValue(float(s.bright_line_suppression))
        self.line_sens.setValue(int(s.line_art_sensitivity))
        self.line_tex_clean.setValue(int(s.line_art_texture_cleanup))
        self.potrace_turd.setValue(int(s.potrace_turdsize))
        self.potrace_alpha.setValue(float(s.potrace_alphamax))
        self.raster_colors.setValue(int(s.raster_max_colors))
        self.chroma_weight.setValue(float(s.colour_chroma_weight))
        self.white_cutoff.setValue(int(s.raster_white_threshold))
        self.raster_smooth.setValue(int(s.raster_smoothing))
        self.raster_min_area.setValue(float(s.raster_min_area_px))
        self.raster_eps.setValue(float(s.raster_simplify_eps))
        self.density_slider.setValue(float(s.shading_density_scale))
        self.gamma_slider.setValue(float(s.tonal_gamma))
        self.dark_slider.setValue(float(s.dark_fill_spacing_mm))
        self._select_combo_data(self.obj_pattern_combo, pattern)
        self.obj_angle_spin.setValue(float(angle_deg))

    def apply_preset_by_name(self, name: str) -> bool:
        preset = self._tracing_presets.get(name)
        if preset is None:
            return False
        pattern, angle_deg = apply_preset_dict(self._settings, preset)
        widgets = self._preset_widgets()
        for w in widgets:
            w.blockSignals(True)
        try:
            self._push_preset_to_widgets(pattern, angle_deg)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self.sync_to_settings()
        self.auto_bw_toggled.emit(bool(self._settings.auto_bw_mode))
        self.plot_numbers_toggled.emit(bool(self._settings.plot_region_numbers))
        self.object_shading_pattern_changed.emit(pattern)
        self.object_shading_angle_changed.emit(angle_deg)
        saved_layers = preset.get("layer_states")
        if isinstance(saved_layers, list) and saved_layers:
            self.preset_layer_states_loaded.emit(saved_layers)
        self.btn_retrace.setToolTip("Preset applied - click Trace Image")
        self.preset_applied.emit(name)
        return True

    def _connect_raster_dirty_signals(self) -> None:
        chks = (
            self.chk_remove_bg, self.chk_pass_neural, self.chk_pass_opencv,
            self.chk_pass_shadows, self.chk_pass_color, self.chk_pass_cbn,
            self.chk_pass_photo, self.chk_pass_flow, self.chk_pass_wave,
            self.chk_pass_spiral, self.chk_pass_topo, self.chk_photo_detail,
            self.chk_auto_lum_density, self.chk_force_blacks, self.chk_art_clahe,
            self.chk_ignore_white,
        )
        for chk in chks:
            chk.toggled.connect(self._on_raster_setting_modified)
        sliders = (
            self.black_cutoff, self.ink_protect, self.flow_length, self.flow_smooth,
            self.flow_density, self.wave_spacing, self.wave_amp, self.wave_edge_lock,
            self.spiral_spacing, self.spiral_amp, self.topo_levels, self.topo_smooth,
            self.art_shadow_lift, self.art_unsharp, self.bright_suppress,
            self.line_sens, self.line_tex_clean, self.raster_colors, self.raster_smooth,
        )
        for sl in sliders:
            sl.value_committed.connect(self._on_raster_setting_modified)
        spins = (
            self.bg_cutoff, self.photo_levels, self.art_r_spin, self.art_g_spin,
            self.art_b_spin, self.potrace_turd, self.potrace_alpha, self.chroma_weight,
            self.white_cutoff, self.raster_min_area, self.raster_eps,
        )
        for sp in spins:
            sp.valueChanged.connect(self._on_raster_setting_modified)

    def _on_raster_setting_modified(self, *_args) -> None:
        self.sync_to_settings()
        self.btn_retrace.setToolTip("Settings changed - click Trace Image")
        self.raster_settings_changed.emit()

    def _on_preset_combo_changed(self, _index: int) -> None:
        name = str(self.preset_combo.currentData() or "")
        if name:
            self.apply_preset_by_name(name)

    def _on_apply_preset_clicked(self) -> None:
        name = str(self.preset_combo.currentData() or "")
        if name:
            self.apply_preset_by_name(name)

    def _capture_current_recipe(self) -> dict:
        self.sync_to_settings()
        layer_states = extract_layer_states(self._active_layers_ref) if self._active_layers_ref else None
        return extract_preset_dict(
            self._settings,
            object_pattern=str(self.obj_pattern_combo.currentData() or ""),
            object_angle_deg=float(self.obj_angle_spin.value()),
            layer_states=layer_states,
        )

    def _on_save_preset_clicked(self) -> None:
        cur  = str(self.preset_combo.currentData() or "")
        name, ok = QInputDialog.getText(self, "Save Tracing Preset", "Preset name:", text=cur)
        if not ok or not name.strip():
            return
        recipe = self._capture_current_recipe()
        self._tracing_presets = save_tracing_preset(name.strip(), recipe)
        self._refresh_preset_combo(select_name=name.strip())

    def _on_import_preset_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Tracing Preset", "", "JSON Presets (*.json)"
        )
        if not path:
            return
        try:
            name, presets = import_tracing_preset_file(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))
            return
        self._tracing_presets = presets
        self._refresh_preset_combo(select_name=name)
        self.apply_preset_by_name(name)

    def _on_export_preset_clicked(self) -> None:
        name = str(self.preset_combo.currentData() or "Custom Preset")
        default_name = f"{name.replace(' ', '_')}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Tracing Preset", default_name, "JSON Presets (*.json)"
        )
        if not path:
            return
        export_tracing_preset_file(name, self._capture_current_recipe(), Path(path))

    def _on_delete_preset_clicked(self) -> None:
        name = str(self.preset_combo.currentData() or "")
        if not name:
            return
        removed, presets = delete_tracing_preset(name)
        if not removed and is_builtin_preset(name):
            QMessageBox.information(self, "Built-In Preset", f"'{name}' is a built-in preset and cannot be deleted.")
            return
        self._tracing_presets = presets
        self._refresh_preset_combo()

    def _apply_photo_portrait_preset(self) -> None:
        self.apply_preset_by_name("Photo Portrait (alpha)")
