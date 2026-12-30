# @author Alexey Ivanov
"""Data models and default configuration for PlotterSlicer."""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

Point2D = Tuple[float, float]


SHADING_SQUIGGLE   = "continuous_squiggle"
SHADING_SERPENTINE = "serpentine_hatch"
SHADING_STANDARD   = "standard_hatch"
SHADING_CROSS      = "cross_hatch"
SHADING_SOLID      = "solid_fill"

VECTORIZE_LINE_AND_COLOR = "line_and_color"
VECTORIZE_LINE_ONLY      = "line_only"
VECTORIZE_COLOR_ONLY     = "color_only"
VECTORIZE_CBN            = "colour_by_number"

CBN_MODE_COLOURING_PAGE = "cbn_colouring_page"
CBN_MODE_MULTI_PEN      = "cbn_multi_pen"

PREPROCESS_NEURAL     = "neural_ink"
PREPROCESS_INK        = "ink_extraction"
PREPROCESS_BRIGHTNESS = "brightness_cutoff"


@dataclass
class PlotterSettings:
    """Global machine, Z-height, speed, hatching, and raster settings."""

    # Bed, printable boundary, and interactive placement
    bed_width_mm:       float           = 200.0
    bed_height_mm:      float           = 200.0
    bound_x_mm:         float           = 25.0
    bound_y_mm:         float           = 25.0
    print_width_mm:     float           = 150.0
    print_height_mm:    float           = 150.0
    lock_image:         bool            = False
    lock_boundary:      bool            = False
    auto_center:        bool            = True
    art_center_x_mm:    Optional[float] = None
    art_center_y_mm:    Optional[float] = None
    art_scale_override: Optional[float] = None

    # Pen Z heights and feedrates
    z_draw_mm:   float = 1.4
    z_travel_mm: float = 4.0
    pen_tip_mm:  float = 0.40
    feed_draw:   int   = 2500
    feed_travel: int   = 5000
    feed_z:      int   = 300

    # Curve flattening and skirt
    curve_steps:     int   = 6
    enable_skirt:    bool  = True
    skirt_margin_mm: float = 5.0

    # Pen swap park position
    swap_park_x: float = 100.0
    swap_park_y: float = 100.0

    # Shading and hatching
    hatch_enabled:              bool  = True
    shading_mode:               str   = SHADING_SQUIGGLE
    hatch_spacing_mm:           float = 1.5
    hatch_angle_deg:            float = 45.0
    shading_inset_mm:           float = 0.6
    shading_density_scale:      float = 1.0
    tonal_gamma:                float = 1.15
    dark_fill_spacing_mm:       float = 0.45
    vary_angle_by_region:       bool  = False
    squiggle_amp_mm:            float = 0.0
    squiggle_freq:              float = 0.0
    cross_hatch:                bool  = False
    cross_hatch_dark_threshold: float = 0.45

    # Stackable raster trace passes
    pass_neural_ink:         bool  = True
    pass_opencv_ink:         bool  = False
    pass_brightness_shadows: bool  = False
    pass_color_regions:      bool  = True
    pass_cbn_labels:         bool  = False
    pass_photo_engraving:    bool  = False
    remove_background:       bool  = False
    bg_subject_cutoff:       float = 0.45
    photo_levels:            int   = 4
    photo_detail_lines:      bool  = True
    bright_line_suppression: float = 0.0
    auto_bw_mode:            bool  = False
    auto_luminance_density:  bool  = False
    force_solid_blacks:      bool  = False
    black_fill_cutoff:       int   = 55
    ink_protect_margin_px:   int   = 0
    plot_region_numbers:     bool  = False

    # Flow-field painterly stroke pass
    pass_flow_field_strokes: bool  = False
    flow_stroke_length_px:   int   = 18
    flow_smoothness:         float = 4.0
    flow_density_threshold:  float = 0.25

    # Original plotter-art passes (wave scanlines, spiral halftone, topo contours)
    pass_wave_scanlines:  bool  = False
    wave_spacing_px:      int   = 8
    wave_amplitude_px:    float = 3.5
    wave_edge_lock:       float = 0.6
    pass_spiral_halftone: bool  = False
    spiral_spacing_px:    float = 6.0
    spiral_amplitude_px:  float = 2.8
    pass_topo_contours:   bool  = False
    topo_levels:          int   = 8
    topo_smoothness:      float = 3.0

    # Pre-processing tonal separation controls for artistic/halftone passes
    art_shadow_lift:      float = 0.0
    art_clahe_enabled:    bool  = True
    art_unsharp_amount:   float = 0.0
    art_r_weight:         float = 0.299
    art_g_weight:         float = 0.587
    art_b_weight:         float = 0.114

    # Raster-to-vector tracing parameters (PNG / JPEG)
    vectorize_mode:           str   = VECTORIZE_LINE_AND_COLOR
    potrace_preprocess:       str   = PREPROCESS_NEURAL
    potrace_turdsize:         int   = 25
    potrace_alphamax:         float = 1.0
    potrace_opttolerance:     float = 0.2
    line_art_sensitivity:     int   = 7
    line_art_texture_cleanup: int   = 4
    line_art_min_length_px:   float = 6.0
    raster_max_colors:        int   = 5
    colour_chroma_weight:     float = 1.6
    raster_smoothing:         int   = 5
    raster_simplify_eps:      float = 1.5
    raster_min_area_px:       float = 80.0
    raster_ignore_white:      bool  = True
    raster_white_threshold:   int   = 235

    # Colour-by-Number settings
    cbn_auto_colors:    bool = True
    cbn_color_count:    int  = 6
    cbn_plot_mode:      str  = CBN_MODE_COLOURING_PAGE
    cbn_include_legend: bool = True

    # Path optimization & viewport
    optimize_paths:      bool = True
    use_opengl_viewport: bool = True

    # Modular G-code dialect & feature toggles
    gcode_dialect:           str   = "marlin_z"
    gcode_auto_home:         bool  = True
    gcode_disable_steppers:  bool  = False
    gcode_pen_change_pause:  bool  = True
    gcode_dwell_enabled:     bool  = False
    gcode_dwell_s:           float = 0.15
    servo_pen_down_pwm:      int   = 255
    servo_pen_up_pwm:        int   = 0
    custom_start_gcode:      str   = "G21\nG90\nG28"
    custom_end_gcode:        str   = "G0 X0 Y0"
    custom_pen_up_gcode:     str   = "G1 Z{z_travel:.2f} F{feed_z}"
    custom_pen_down_gcode:   str   = "G1 Z{z_draw:.2f} F{feed_z}"
    custom_pen_pause_gcode:  str   = "; COLOUR_SWAP {layer_name}"
    update_check_on_startup: bool  = True
    update_skipped_version:  str   = ""

    @property
    def bed_center(self) -> Point2D:
        return (self.bed_width_mm / 2.0, self.bed_height_mm / 2.0)

    def boundary_rect(self) -> Tuple[float, float, float, float]:
        """Return (x, y, w, h) of printable boundary clamped inside the bed."""
        bw = max(10.0, min(self.bed_width_mm, self.print_width_mm))
        bh = max(10.0, min(self.bed_height_mm, self.print_height_mm))
        bx = max(0.0, min(self.bed_width_mm - bw, self.bound_x_mm))
        by = max(0.0, min(self.bed_height_mm - bh, self.bound_y_mm))
        return (bx, by, bw, bh)

    def boundary_center(self) -> Point2D:
        bx, by, bw, bh = self.boundary_rect()
        return (bx + bw / 2.0, by + bh / 2.0)

    @property
    def machine_profile(self) -> "MachineProfile":
        return MachineProfile(
            bed_width_mm=self.bed_width_mm, bed_height_mm=self.bed_height_mm,
            print_width_mm=self.print_width_mm, print_height_mm=self.print_height_mm,
            gcode_dialect=self.gcode_dialect, gcode_auto_home=self.gcode_auto_home,
            gcode_disable_steppers=self.gcode_disable_steppers,
            gcode_pen_change_pause=self.gcode_pen_change_pause,
            gcode_dwell_enabled=self.gcode_dwell_enabled, gcode_dwell_s=self.gcode_dwell_s,
            enable_skirt=self.enable_skirt, optimize_paths=self.optimize_paths,
        )

    @property
    def pen_settings(self) -> "PenSettings":
        return PenSettings(
            z_draw_mm=self.z_draw_mm, z_travel_mm=self.z_travel_mm, pen_tip_mm=self.pen_tip_mm,
            feed_draw=self.feed_draw, feed_travel=self.feed_travel, feed_z=self.feed_z,
            servo_pen_down_pwm=self.servo_pen_down_pwm, servo_pen_up_pwm=self.servo_pen_up_pwm,
        )

    @property
    def shading_settings(self) -> "ShadingSettings":
        return ShadingSettings(
            hatch_enabled=self.hatch_enabled, shading_mode=self.shading_mode,
            hatch_spacing_mm=self.hatch_spacing_mm, hatch_angle_deg=self.hatch_angle_deg,
            shading_inset_mm=self.shading_inset_mm, shading_density_scale=self.shading_density_scale,
            tonal_gamma=self.tonal_gamma, dark_fill_spacing_mm=self.dark_fill_spacing_mm,
            vary_angle_by_region=self.vary_angle_by_region,
        )

    @property
    def vectorizer_settings(self) -> "VectorizerSettings":
        return VectorizerSettings(
            pass_neural_ink=self.pass_neural_ink, pass_opencv_ink=self.pass_opencv_ink,
            pass_brightness_shadows=self.pass_brightness_shadows,
            pass_color_regions=self.pass_color_regions, pass_photo_engraving=self.pass_photo_engraving,
            remove_background=self.remove_background, bright_line_suppression=self.bright_line_suppression,
            auto_luminance_density=self.auto_luminance_density, force_solid_blacks=self.force_solid_blacks,
        )


@dataclass(frozen=True)
class MachineProfile:
    bed_width_mm:           float
    bed_height_mm:          float
    print_width_mm:         float
    print_height_mm:        float
    gcode_dialect:          str
    gcode_auto_home:        bool
    gcode_disable_steppers: bool
    gcode_pen_change_pause: bool
    gcode_dwell_enabled:    bool
    gcode_dwell_s:          float
    enable_skirt:           bool
    optimize_paths:         bool


@dataclass(frozen=True)
class PenSettings:
    z_draw_mm:          float
    z_travel_mm:        float
    pen_tip_mm:         float
    feed_draw:          int
    feed_travel:        int
    feed_z:             int
    servo_pen_down_pwm: int
    servo_pen_up_pwm:   int


@dataclass(frozen=True)
class ShadingSettings:
    hatch_enabled:         bool
    shading_mode:          str
    hatch_spacing_mm:      float
    hatch_angle_deg:       float
    shading_inset_mm:      float
    shading_density_scale: float
    tonal_gamma:           float
    dark_fill_spacing_mm:  float
    vary_angle_by_region:  bool


@dataclass(frozen=True)
class VectorizerSettings:
    pass_neural_ink:         bool
    pass_opencv_ink:         bool
    pass_brightness_shadows: bool
    pass_color_regions:      bool
    pass_photo_engraving:    bool
    remove_background:       bool
    bright_line_suppression: float
    auto_luminance_density:  bool
    force_solid_blacks:      bool


@dataclass
class Polyline:
    """Ordered 2D polyline in either source or bed-mm coordinates."""

    points:        List[Point2D]
    is_hatch:      bool            = False
    is_closed:     bool            = False
    z_override:    Optional[float] = None
    feed_override: Optional[int]   = None


@dataclass
class FilledRegion:
    """Closed 2D polygon with optional interior holes, stable ID, and pole center."""

    exterior:  List[Point2D]
    holes:     List[List[Point2D]] = field(default_factory=list)
    z_index:   int                 = 0
    region_id: int                 = 0
    center:    Optional[Point2D]   = None
    radius:    float               = 0.0


@dataclass
class ColourLayer:
    """Group of drawable outlines, filled regions, and generated hatches for one pen colour."""

    name:            str
    hex_color:       str
    enabled:         bool               = True
    shading_enabled: bool               = True
    spacing_scale:   float              = 1.0
    shading_mode:    Optional[str]      = None
    spacing_mm:      Optional[float]    = None
    angle_deg:       Optional[float]    = None
    draw_outlines:   bool               = True
    mean_luminance:  Optional[float]    = None
    outlines:        List[Polyline]     = field(default_factory=list)
    regions:         List[FilledRegion] = field(default_factory=list)
    hatches:         List[Polyline]     = field(default_factory=list)

    def all_polylines(self) -> List[Polyline]:
        return list(self.outlines) + list(self.hatches)

    def luminance(self) -> float:
        """Return perceptual luminance in [0.0, 1.0] from hex_color."""
        hx = self.hex_color.lstrip("#")
        if len(hx) != 6:
            return 0.0
        r = int(hx[0:2], 16) / 255.0
        g = int(hx[2:4], 16) / 255.0
        b = int(hx[4:6], 16) / 255.0
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def effective_luminance(self) -> float:
        """Return measured pixel luminance if available, else hex_color luminance."""
        if self.mean_luminance is not None:
            return max(0.0, min(1.0, float(self.mean_luminance)))
        return self.luminance()

    def darkness_tag(self) -> str:
        """Human-readable darkness label for the Colour Layers UI list."""
        lum = self.effective_luminance()
        pct = int(round(lum * 100.0))
        if lum < 0.22: return f"Black {pct}%"
        if lum < 0.45: return f"Dark {pct}%"
        if lum < 0.70: return f"Mid {pct}%"
        if lum < 0.85: return f"Light {pct}%"
        return f"White {pct}%"


@dataclass
class PlotJob:
    """Complete sliced job ready for preview, G-code export, or streaming."""

    source_path: str
    layers: List[ColourLayer] = field(default_factory=list)
    bed_bounds: Optional[Tuple[float, float, float, float]] = None
    annotations: List[Tuple[float, float, str]] = field(default_factory=list)
