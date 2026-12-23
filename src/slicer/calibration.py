"""Built-in 2D pen plotter calibration pattern generators."""

import math
from dataclasses import dataclass
from typing import List, Tuple

from shapely.geometry import Polygon

from src.core.optimizer import compute_bounds, optimize_polylines
from src.core.settings import (
    SHADING_CROSS,
    SHADING_SERPENTINE,
    ColourLayer,
    PlotJob,
    PlotterSettings,
    Point2D,
    Polyline,
)
from src.slicer.hatching import _hatch_polygon


@dataclass
class CalibrationSpec:
    """Metadata and user-facing reading guide for a calibration test."""

    key: str
    title: str
    guide: str


CALIBRATION_SPECS: List[CalibrationSpec] = [
    CalibrationSpec(
        key="bed_level",
        title="1. Bed Levelling Test (5-Point Grid)",
        guide=(
            "Plots a 150x150 mm boundary box, full corner-to-corner X diagonals, "
            "4 corner targets, and 1 centre target.\n\n"
            "How to read:\n"
            "- Faint or missing lines in a corner: raise that corner knob slightly.\n"
            "- Heavy/crushed ink or paper drag: lower that corner knob slightly.\n"
            "- Diagonals skipping in the middle: indicates bed bowing (check centre Z_DRAW)."
        ),
    ),
    CalibrationSpec(
        key="hatch_density",
        title="2. Shading & Hatch Density Test",
        guide=(
            "Plots two rows of 20x20 mm squares at progressive hatch spacings "
            "(2.0, 1.5, 1.0, 0.7, 0.5, 0.3 mm).\n"
            "Top row: single-direction 45 deg hatching.\n"
            "Bottom row: cross-hatching (45 deg and -45 deg).\n\n"
            "How to read:\n"
            "- Pick the widest spacing that still looks solid for your pen tip.\n"
            "- Avoid spacings that bleed through or shred the paper."
        ),
    ),
    CalibrationSpec(
        key="z_step",
        title="3. Pen Pressure / Z-Height Step Test",
        guide=(
            "Plots 6 horizontal test strips (straight line + wave + circle) at "
            "stepped Z heights around your current Global Z_DRAW "
            "(+0.6, +0.4, +0.2, 0.0, -0.2, -0.4 mm, clamped >= 0.0 mm).\n\n"
            "How to read:\n"
            "- Inspect the exact Z label shown beside each strip in the preview.\n"
            "- Pick the crispest continuous line with clean curves and enter that "
            "value into Global Z_DRAW."
        ),
    ),
    CalibrationSpec(
        key="speed_backlash",
        title="4. Speed & Backlash / Precision Test",
        guide=(
            "Plots a 50x50 mm accuracy square, nested concentric circles, and "
            "three sharp zigzag tracks at F1500, F2500, and F4000.\n\n"
            "How to read:\n"
            "- Measure the 50x50 mm square with a ruler for X/Y step accuracy.\n"
            "- Oval circles or gaps where circle ends meet indicate belt backlash "
            "or pen mount flex.\n"
            "- Compare zigzag corners across speeds to pick your cleanest Draw Speed."
        ),
    ),
]


def _rect_poly(
    x: float,
    y: float,
    w: float,
    h: float,
    z_override=None,
    feed_override=None,
) -> Polyline:
    return Polyline(
        points=[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)],
        is_closed=True,
        z_override=z_override,
        feed_override=feed_override,
    )


def _circle_poly(
    cx: float,
    cy: float,
    radius: float,
    segments: int = 36,
    z_override=None,
    feed_override=None,
) -> Polyline:
    pts: List[Point2D] = []
    for i in range(segments + 1):
        ang = 2.0 * math.pi * i / float(segments)
        pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    return Polyline(
        points=pts,
        is_closed=True,
        z_override=z_override,
        feed_override=feed_override,
    )


def build_bed_level_test(settings: PlotterSettings) -> PlotJob:
    """Generate the exact 150x150 mm 5-point bed levelling grid scaled to printable area."""
    cx, cy = settings.bed_center
    side = min(settings.print_width_mm, settings.print_height_mm)
    scale = side / 150.0
    ox = cx - side / 2.0
    oy = cy - side / 2.0

    def map_pt(x: float, y: float) -> Point2D:
        # Match SVG top-down coordinates inverted onto printer bottom-left bed.
        return (ox + x * scale, oy + (150.0 - y) * scale)

    def map_rect(x: float, y: float, w: float, h: float) -> Polyline:
        pts = [
            map_pt(x, y),
            map_pt(x + w, y),
            map_pt(x + w, y + h),
            map_pt(x, y + h),
            map_pt(x, y),
        ]
        return Polyline(points=pts, is_closed=True)

    def map_circle(ccx: float, ccy: float, r: float) -> Polyline:
        bx, by = map_pt(ccx, ccy)
        return _circle_poly(bx, by, r * scale, segments=32)

    outlines: List[Polyline] = [
        # Outer 150x150 boundary box
        map_rect(0, 0, 150, 150),
        # Full corner-to-corner X diagonals
        Polyline(points=[map_pt(0, 0), map_pt(150, 150)]),
        Polyline(points=[map_pt(150, 0), map_pt(0, 150)]),
    ]

    # 4 corner targets: (8,8), (118,8), (8,118), (118,118)
    for tx, ty in ((8, 8), (118, 8), (8, 118), (118, 118)):
        outlines.append(map_rect(tx, ty, 24, 24))
        outlines.append(map_rect(tx + 6, ty + 6, 12, 12))
        outlines.append(map_circle(tx + 12, ty + 12, 3))

    # Centre target at (60,60): 30x30 outer, 18x18 inner, r=4 circle at (75,75)
    outlines.append(map_rect(60, 60, 30, 30))
    outlines.append(map_rect(66, 66, 18, 18))
    outlines.append(map_circle(75, 75, 4))

    if settings.optimize_paths:
        outlines = optimize_polylines(outlines, start=settings.bed_center)

    layer = ColourLayer(name="Bed Level Grid", hex_color="#111111", outlines=outlines)
    return PlotJob(
        source_path="calibration:bed_level",
        layers=[layer],
        bed_bounds=compute_bounds([layer]),
    )


def build_hatch_density_test(settings: PlotterSettings) -> PlotJob:
    """Generate 2 rows of 20x20 mm squares testing progressive hatch spacings."""
    spacings = [2.0, 1.5, 1.0, 0.7, 0.5, 0.3]
    box_size = 20.0
    gap = 4.0
    total_w = len(spacings) * box_size + (len(spacings) - 1) * gap
    cx, cy = settings.bed_center
    start_x = max(5.0, cx - total_w / 2.0)

    row_top_y = cy + 6.0
    row_bot_y = cy - box_size - 10.0

    top_mode = settings.shading_mode
    bot_mode = SHADING_SERPENTINE if top_mode == SHADING_CROSS else SHADING_CROSS

    outlines: List[Polyline] = []
    hatches: List[Polyline] = []
    annotations: List[Tuple[float, float, str]] = [
        (start_x, row_top_y + box_size + 5.0, f"Mode: {top_mode} ({settings.hatch_angle_deg:.0f} deg)"),
        (start_x, row_bot_y - 6.0, f"Comparison: {bot_mode}"),
    ]

    for idx, spacing in enumerate(spacings):
        x0 = start_x + idx * (box_size + gap)

        # Top row: selected Shading Mode
        top_rect = _rect_poly(x0, row_top_y, box_size, box_size)
        outlines.append(top_rect)
        top_poly = Polygon(top_rect.points)
        hatches.extend(
            _hatch_polygon(
                top_poly,
                spacing,
                settings.hatch_angle_deg,
                mode=top_mode,
                amp_override=settings.squiggle_amp_mm,
                freq_override=settings.squiggle_freq,
            )
        )
        annotations.append((x0 + 2.0, row_top_y - 4.0, f"{spacing:.1f}mm"))

        # Bottom row: comparison mode
        bot_rect = _rect_poly(x0, row_bot_y, box_size, box_size)
        outlines.append(bot_rect)
        bot_poly = Polygon(bot_rect.points)
        hatches.extend(
            _hatch_polygon(bot_poly, spacing, settings.hatch_angle_deg, mode=bot_mode)
        )

    layer = ColourLayer(
        name="Hatch Density Test",
        hex_color="#111111",
        outlines=outlines,
        hatches=hatches,
    )
    return PlotJob(
        source_path="calibration:hatch_density",
        layers=[layer],
        bed_bounds=compute_bounds([layer]),
        annotations=annotations,
    )


def build_z_step_test(settings: PlotterSettings) -> PlotJob:
    """Generate 6 horizontal strips stepped around Z_DRAW (+0.6 to -0.4 mm, clamped >= 0)."""
    offsets = [0.6, 0.4, 0.2, 0.0, -0.2, -0.4]
    cx, cy = settings.bed_center
    strip_gap = 18.0
    total_h = (len(offsets) - 1) * strip_gap
    top_y = cy + total_h / 2.0

    x_start = cx - 55.0
    x_line_end = cx + 5.0
    x_wave_start = cx + 10.0
    x_wave_end = cx + 42.0
    x_circle = cx + 54.0

    outlines: List[Polyline] = []
    annotations: List[Tuple[float, float, str]] = []

    for idx, delta in enumerate(offsets):
        z_val = max(0.0, round(settings.z_draw_mm + delta, 2))
        y = top_y - idx * strip_gap

        # Straight line segment
        outlines.append(
            Polyline(points=[(x_start, y), (x_line_end, y)], z_override=z_val)
        )

        # Wavy sine curve
        wave_pts: List[Point2D] = []
        steps = 28
        for i in range(steps + 1):
            t = i / float(steps)
            wx = x_wave_start + t * (x_wave_end - x_wave_start)
            wy = y + 3.5 * math.sin(t * 4.0 * math.pi)
            wave_pts.append((wx, wy))
        outlines.append(Polyline(points=wave_pts, z_override=z_val))

        # Small circle
        outlines.append(_circle_poly(x_circle, y, 4.5, segments=28, z_override=z_val))

        sign = "+" if delta > 0 else ""
        annotations.append(
            (x_start - 20.0, y + 1.0, f"Z={z_val:.2f} ({sign}{delta:.1f})")
        )

    layer = ColourLayer(
        name="Z-Height Step Test",
        hex_color="#111111",
        outlines=outlines,
    )
    return PlotJob(
        source_path="calibration:z_step",
        layers=[layer],
        bed_bounds=compute_bounds([layer]),
        annotations=annotations,
    )


def build_speed_backlash_test(
    settings: PlotterSettings,
    speeds: Tuple[int, int, int] = (1500, 2500, 4000),
) -> PlotJob:
    """Generate a 50x50 mm square, nested circles, and sharp zigzags at 3 feedrates."""
    cx, cy = settings.bed_center
    outlines: List[Polyline] = []
    annotations: List[Tuple[float, float, str]] = []

    # Top-left: 50x50 mm dimensional accuracy square
    sq_x = cx - 65.0
    sq_y = cy + 10.0
    outlines.append(_rect_poly(sq_x, sq_y, 50.0, 50.0))
    annotations.append((sq_x + 8.0, sq_y + 53.0, "50x50 mm Square"))

    # Top-right: nested concentric circles (r=22, 15, 8 mm)
    cc_x = cx + 35.0
    cc_y = cy + 35.0
    for r in (22.0, 15.0, 8.0):
        outlines.append(_circle_poly(cc_x, cc_y, r, segments=48))
    annotations.append((cc_x - 20.0, cc_y + 25.0, "Backlash Circles"))

    # Bottom: 3 sharp zigzag tracks at selectable draw feedrates
    zig_x0 = cx - 60.0
    zig_w = 120.0
    peaks = 10
    step_x = zig_w / float(peaks)

    for idx, feed in enumerate(speeds):
        base_y = cy - 12.0 - idx * 22.0
        pts: List[Point2D] = []
        for i in range(peaks + 1):
            px = zig_x0 + i * step_x
            py = base_y + (7.0 if i % 2 == 1 else -7.0)
            pts.append((px, py))
        outlines.append(Polyline(points=pts, feed_override=int(feed)))
        annotations.append((zig_x0 - 15.0, base_y + 1.0, f"F{int(feed)}"))

    layer = ColourLayer(
        name="Speed & Backlash Test",
        hex_color="#111111",
        outlines=outlines,
    )
    return PlotJob(
        source_path="calibration:speed_backlash",
        layers=[layer],
        bed_bounds=compute_bounds([layer]),
        annotations=annotations,
    )


def generate_calibration_job(
    test_key: str,
    settings: PlotterSettings,
    speeds: Tuple[int, int, int] = (1500, 2500, 4000),
) -> PlotJob:
    """Dispatch calibration test generation by key."""
    if test_key == "bed_level":
        return build_bed_level_test(settings)
    if test_key == "hatch_density":
        return build_hatch_density_test(settings)
    if test_key == "z_step":
        return build_z_step_test(settings)
    if test_key == "speed_backlash":
        return build_speed_backlash_test(settings, speeds=speeds)
    raise ValueError(f"Unknown calibration test: {test_key}")
