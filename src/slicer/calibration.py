# @author Alexey Ivanov
"""Built-in 2D pen plotter calibration tests using abc.ABC."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import math
from typing import Dict, List, Tuple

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
            "Top row: your selected Shading Mode.\n"
            "Bottom row: comparison pass.\n\n"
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
    x: float, y: float, w: float, h: float, z_override=None, feed_override=None
) -> Polyline:
    return Polyline(
        points=[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)],
        is_closed=True,
        z_override=z_override,
        feed_override=feed_override,
    )


def _circle_poly(
    cx: float, cy: float, radius: float, segments: int = 36, z_override=None, feed_override=None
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


# ---- Calibration Test ABC ----

class CalibrationTest(ABC):
    """Base class for built-in plotter calibration patterns."""

    @abstractmethod
    def build(
        self, settings: PlotterSettings, speeds: Tuple[int, int, int] = (1500, 2500, 4000)
    ) -> PlotJob:
        pass


class BedLevelTest(CalibrationTest):
    def build(self, settings, speeds=(1500, 2500, 4000)) -> PlotJob:
        cx, cy = settings.bed_center
        side   = min(settings.print_width_mm, settings.print_height_mm)
        scale  = side / 150.0
        ox     = cx - side / 2.0
        oy     = cy - side / 2.0

        def map_pt(x: float, y: float) -> Point2D:
            return (ox + x * scale, oy + (150.0 - y) * scale)

        def map_rect(x: float, y: float, w: float, h: float) -> Polyline:
            pts = [map_pt(x, y), map_pt(x + w, y), map_pt(x + w, y + h), map_pt(x, y + h), map_pt(x, y)]
            return Polyline(points=pts, is_closed=True)

        def map_circle(ccx: float, ccy: float, r: float) -> Polyline:
            bx, by = map_pt(ccx, ccy)
            return _circle_poly(bx, by, r * scale, segments=32)

        outlines: List[Polyline] = [
            map_rect(0, 0, 150, 150),
            Polyline(points=[map_pt(0, 0), map_pt(150, 150)]),
            Polyline(points=[map_pt(150, 0), map_pt(0, 150)]),
        ]
        for tx, ty in ((8, 8), (118, 8), (8, 118), (118, 118)):
            outlines.append(map_rect(tx, ty, 24, 24))
            outlines.append(map_rect(tx + 6, ty + 6, 12, 12))
            outlines.append(map_circle(tx + 12, ty + 12, 3))

        outlines.append(map_rect(60, 60, 30, 30))
        outlines.append(map_rect(66, 66, 18, 18))
        outlines.append(map_circle(75, 75, 4))

        if settings.optimize_paths:
            outlines = optimize_polylines(outlines, start=settings.bed_center)

        layer = ColourLayer(name="Bed Level Grid", hex_color="#111111", outlines=outlines)
        return PlotJob(source_path="calibration:bed_level", layers=[layer], bed_bounds=compute_bounds([layer]))


class HatchDensityTest(CalibrationTest):
    def build(self, settings, speeds=(1500, 2500, 4000)) -> PlotJob:
        spacings  = [2.0, 1.5, 1.0, 0.7, 0.5, 0.3]
        box_size  = 20.0
        gap       = 4.0
        total_w   = len(spacings) * box_size + (len(spacings) - 1) * gap
        cx, cy    = settings.bed_center
        start_x   = max(5.0, cx - total_w / 2.0)
        row_top_y = cy + 6.0
        row_bot_y = cy - box_size - 10.0

        top_mode = settings.shading_mode
        bot_mode = SHADING_SERPENTINE if top_mode == SHADING_CROSS else SHADING_CROSS

        outlines: List[Polyline] = []
        hatches:  List[Polyline] = []
        annotations: List[Tuple[float, float, str]] = [
            (start_x, row_top_y + box_size + 5.0, f"Mode: {top_mode} ({settings.hatch_angle_deg:.0f} deg)"),
            (start_x, row_bot_y - 6.0, f"Comparison: {bot_mode}"),
        ]

        for idx, spacing in enumerate(spacings):
            x0       = start_x + idx * (box_size + gap)
            top_rect = _rect_poly(x0, row_top_y, box_size, box_size)
            bot_rect = _rect_poly(x0, row_bot_y, box_size, box_size)
            outlines.extend([top_rect, bot_rect])

            hatches.extend(
                _hatch_polygon(
                    Polygon(top_rect.points),
                    spacing,
                    settings.hatch_angle_deg,
                    mode=top_mode,
                    amp_override=settings.squiggle_amp_mm,
                    freq_override=settings.squiggle_freq,
                )
            )
            hatches.extend(
                _hatch_polygon(Polygon(bot_rect.points), spacing, settings.hatch_angle_deg, mode=bot_mode)
            )
            annotations.append((x0 + 2.0, row_top_y - 4.0, f"{spacing:.1f}mm"))

        layer = ColourLayer(name="Hatch Density Test", hex_color="#111111", outlines=outlines, hatches=hatches)
        return PlotJob(
            source_path="calibration:hatch_density",
            layers=[layer],
            bed_bounds=compute_bounds([layer]),
            annotations=annotations,
        )


class ZStepTest(CalibrationTest):
    def build(self, settings, speeds=(1500, 2500, 4000)) -> PlotJob:
        offsets   = [0.6, 0.4, 0.2, 0.0, -0.2, -0.4]
        cx, cy    = settings.bed_center
        strip_gap = 18.0
        top_y     = cy + (len(offsets) - 1) * strip_gap / 2.0
        x_start   = cx - 55.0

        outlines: List[Polyline] = []
        annotations: List[Tuple[float, float, str]] = []

        for idx, delta in enumerate(offsets):
            z_val = max(0.0, round(settings.z_draw_mm + delta, 2))
            y     = top_y - idx * strip_gap

            outlines.append(Polyline(points=[(x_start, y), (cx + 5.0, y)], z_override=z_val))
            outlines.append(self._wave_poly(cx + 10.0, cx + 42.0, y, z_val))
            outlines.append(_circle_poly(cx + 54.0, y, 4.5, segments=28, z_override=z_val))

            sign = "+" if delta > 0 else ""
            annotations.append((x_start - 20.0, y + 1.0, f"Z={z_val:.2f} ({sign}{delta:.1f})"))

        layer = ColourLayer(name="Z-Height Step Test", hex_color="#111111", outlines=outlines)
        return PlotJob(
            source_path="calibration:z_step",
            layers=[layer],
            bed_bounds=compute_bounds([layer]),
            annotations=annotations,
        )

    def _wave_poly(self, x0: float, x1: float, y: float, z_val: float) -> Polyline:
        pts: List[Point2D] = []
        for i in range(29):
            t = i / 28.0
            pts.append((x0 + t * (x1 - x0), y + 3.5 * math.sin(t * 4.0 * math.pi)))
        return Polyline(points=pts, z_override=z_val)


class SpeedBacklashTest(CalibrationTest):
    def build(self, settings, speeds=(1500, 2500, 4000)) -> PlotJob:
        cx, cy = settings.bed_center
        outlines: List[Polyline] = []
        annotations: List[Tuple[float, float, str]] = []

        # 50x50 mm accuracy square
        sq_x = cx - 65.0
        sq_y = cy + 10.0
        outlines.append(_rect_poly(sq_x, sq_y, 50.0, 50.0))
        annotations.append((sq_x + 8.0, sq_y + 53.0, "50x50 mm Square"))

        # Nested concentric circles
        cc_x = cx + 35.0
        cc_y = cy + 35.0
        for r in (22.0, 15.0, 8.0):
            outlines.append(_circle_poly(cc_x, cc_y, r, segments=48))
        annotations.append((cc_x - 20.0, cc_y + 25.0, "Backlash Circles"))

        # 3 zigzag speed tracks
        zig_x0 = cx - 60.0
        step_x = 120.0 / 10.0
        for idx, feed in enumerate(speeds):
            base_y = cy - 12.0 - idx * 22.0
            pts    = [(zig_x0 + i * step_x, base_y + (7.0 if i % 2 == 1 else -7.0)) for i in range(11)]
            outlines.append(Polyline(points=pts, feed_override=int(feed)))
            annotations.append((zig_x0 - 15.0, base_y + 1.0, f"F{int(feed)}"))

        layer = ColourLayer(name="Speed & Backlash Test", hex_color="#111111", outlines=outlines)
        return PlotJob(
            source_path="calibration:speed_backlash",
            layers=[layer],
            bed_bounds=compute_bounds([layer]),
            annotations=annotations,
        )


_TESTS: Dict[str, CalibrationTest] = {
    "bed_level":      BedLevelTest(),
    "hatch_density":  HatchDensityTest(),
    "z_step":         ZStepTest(),
    "speed_backlash": SpeedBacklashTest(),
}


def generate_calibration_job(
    test_key: str,
    settings: PlotterSettings,
    speeds: Tuple[int, int, int] = (1500, 2500, 4000),
) -> PlotJob:
    test = _TESTS.get(test_key)
    if test is None:
        raise ValueError(f"Unknown calibration test: {test_key}")
    return test.build(settings, speeds=speeds)
