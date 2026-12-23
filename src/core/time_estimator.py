# @author Alexey Ivanov
"""Pre-plot G-code draw time estimator and duration formatters."""

from dataclasses import dataclass
import math
import re
from typing import List, Optional

from src.core.settings import PlotterSettings

_PARAM_RE = re.compile(r"([XYZF])([-+]?\d*\.?\d+)")


@dataclass
class TimeEstimate:
    draw_sec:     float
    travel_sec:   float
    z_sec:        float
    overhead_sec: float
    total_sec:    float
    draw_mm:      float
    travel_mm:    float
    z_lifts:      int
    segments:     int


def format_duration(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    h, rem = divmod(secs, 3600)
    m, s   = divmod(rem, 60)
    if h > 0: return f"{h}h {m:02d}m {s:02d}s"
    if m > 0: return f"{m}m {s:02d}s"
    return f"{s}s"


def format_mmss(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    m, s = divmod(secs, 60)
    return f"{m:02d}:{s:02d}"


def _parse_params(cmd: str) -> dict:
    return {k: float(v) for k, v in _PARAM_RE.findall(cmd)}


def estimate_gcode_time(gcode_lines: List[str], settings: PlotterSettings) -> TimeEstimate:
    """Estimate real-world Marlin plot time including acceleration and handshake overhead."""
    cx, cy = settings.bed_center
    x, y, z = cx, cy, settings.z_travel_mm
    feed    = float(settings.feed_travel)

    draw_sec = travel_sec = z_sec = 0.0
    draw_mm  = travel_mm  = 0.0
    z_lifts  = segments   = 0
    motion_lines = 0

    for raw in gcode_lines:
        cmd = raw.split(";", 1)[0].strip()
        if not cmd: continue
        if cmd.startswith("G28"):
            z_sec += 4.0
            x, y, z = 0.0, 0.0, 0.0
            continue
        if not (cmd.startswith("G0 ") or cmd.startswith("G1 ")):
            continue

        params = _parse_params(cmd)
        if "F" in params and params["F"] > 0:
            feed = params["F"]

        nx = params.get("X", x)
        ny = params.get("Y", y)
        nz = params.get("Z", z)

        dz  = abs(nz - z)
        dxy = math.hypot(nx - x, ny - y)
        motion_lines += 1

        if dz > 1e-4:
            z_sec += (dz / max(1.0, feed)) * 60.0
            if nz > z and nz >= settings.z_travel_mm - 0.5:
                z_lifts += 1
        if dxy > 1e-4:
            dt = (dxy / max(1.0, feed)) * 60.0
            if nz <= settings.z_draw_mm + 0.5:
                draw_mm  += dxy
                draw_sec += dt
                segments += 1
            else:
                travel_mm  += dxy
                travel_sec += dt

        x, y, z = nx, ny, nz

    # Account for Marlin junction acceleration and serial ok-handshake latency.
    base_sec     = draw_sec + travel_sec + z_sec
    overhead_sec = base_sec * 0.15 + motion_lines * 0.015
    total_sec    = base_sec + overhead_sec

    return TimeEstimate(
        draw_sec=draw_sec,
        travel_sec=travel_sec,
        z_sec=z_sec,
        overhead_sec=overhead_sec,
        total_sec=total_sec,
        draw_mm=draw_mm,
        travel_mm=travel_mm,
        z_lifts=z_lifts,
        segments=segments,
    )
