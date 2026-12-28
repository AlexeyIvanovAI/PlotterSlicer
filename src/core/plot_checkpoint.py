# @author Alexey Ivanov
"""Persistent plot checkpoint manager and safe hardware resume G-code builder."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from typing import List, Optional, Tuple

from src.core.gcode import MARKER_INITIAL_Z
from src.core.paths import get_user_data_dir

_RE_COORD = re.compile(r"\b([XYZF])([-+]?\d*\.?\d+)")


@dataclass
class PlotCheckpoint:
    """Serialized state of an active, interrupted, or completed plot job."""

    source_name:           str   = "plot.gcode"
    total_lines:           int   = 0
    last_acked_line:       int   = -1
    last_safe_stroke_line: int   = 0
    percent_complete:      float = 0.0
    status:                str   = "idle"
    units:                 str   = "G21"
    positioning:           str   = "G90"
    feed_draw:             float = 2500.0
    feed_travel:           float = 5000.0
    feed_z:                float = 300.0
    pen_up_z:              float = 4.0
    pen_down_z:            float = 1.4
    last_x:                float = 0.0
    last_y:                float = 0.0
    error_message:         str   = ""
    updated_at:            str   = ""


class ModalStateTracker:
    """Tracks active G-code modal state and last pen-up travel line across streamed lines."""

    def __init__(self, z_draw_mm: float = 1.4, z_travel_mm: float = 4.0, feed_z: float = 300.0):
        self.units:                 str   = "G21"
        self.positioning:           str   = "G90"
        self.feed_draw:             float = 2500.0
        self.feed_travel:           float = 5000.0
        self.feed_z:                float = float(feed_z)
        self.pen_up_z:              float = float(z_travel_mm)
        self.pen_down_z:            float = float(z_draw_mm)
        self.last_x:                float = 0.0
        self.last_y:                float = 0.0
        self.last_z:                float = float(z_travel_mm)
        self.last_safe_stroke_line: int   = 0

    def _apply_z(self, val: float) -> None:
        self.last_z = val
        if val > self.pen_down_z + 0.10:
            self.pen_up_z = val
        else:
            self.pen_down_z = val

    def _apply_coords(self, cmd: str, has_g0: bool, has_g1: bool) -> Tuple[bool, bool]:
        has_xy = False
        has_z  = False
        for axis, raw_val in _RE_COORD.findall(cmd):
            val = float(raw_val)
            if axis == "X":
                self.last_x = val
                has_xy = True
                continue
            if axis == "Y":
                self.last_y = val
                has_xy = True
                continue
            if axis == "Z":
                self._apply_z(val)
                has_z = True
                continue
            if axis == "F":
                self._apply_feed(val, has_g0, has_g1, has_xy, has_z)
        return has_xy, has_z

    def _apply_feed(self, val: float, has_g0: bool, has_g1: bool, has_xy: bool, has_z: bool) -> None:
        if has_z and not has_xy:
            self.feed_z = val
        elif has_g0 or (self.last_z > self.pen_down_z + 0.05):
            self.feed_travel = val
        elif has_g1:
            self.feed_draw = val

    def advance(self, line_idx: int, raw_line: str) -> None:
        cmd = raw_line.split(";", 1)[0].strip().upper()
        if not cmd:
            return
        tokens = cmd.split()
        if "G20" in tokens: self.units = "G20"
        if "G21" in tokens: self.units = "G21"
        if "G90" in tokens: self.positioning = "G90"
        if "G91" in tokens: self.positioning = "G91"

        has_g0 = tokens[0] == "G0"
        has_g1 = tokens[0] == "G1"
        if not (has_g0 or has_g1):
            return

        has_xy, has_z = self._apply_coords(cmd, has_g0, has_g1)
        pen_is_up = self.last_z > (self.pen_down_z + 0.05)
        # Any pen-up travel or Z-lift marks a clean, ink-free resume boundary.
        if (has_z and pen_is_up) or (has_xy and pen_is_up):
            self.last_safe_stroke_line = int(line_idx)


def parse_line_xy(raw_line: str) -> Tuple[Optional[float], Optional[float]]:
    """Extract X and Y coordinates from a G-code line if present."""
    cmd = raw_line.split(";", 1)[0].strip().upper()
    x_val: Optional[float] = None
    y_val: Optional[float] = None
    for axis, raw_val in _RE_COORD.findall(cmd):
        if axis == "X": x_val = float(raw_val)
        elif axis == "Y": y_val = float(raw_val)
    return x_val, y_val


def _find_resume_xy(
    checkpoint: PlotCheckpoint, gcode_lines: List[str], resume_idx: int
) -> Tuple[float, float]:
    for idx in range(resume_idx, min(len(gcode_lines), resume_idx + 12)):
        x_val, y_val = parse_line_xy(gcode_lines[idx])
        if x_val is not None or y_val is not None:
            return (
                x_val if x_val is not None else checkpoint.last_x,
                y_val if y_val is not None else checkpoint.last_y,
            )
    return checkpoint.last_x, checkpoint.last_y


def build_resume_gcode(
    checkpoint: PlotCheckpoint,
    gcode_lines: List[str],
    confirm_z: bool = False,
) -> Tuple[List[str], int]:
    """Build safe recovery preamble + remaining lines. Returns (resume_lines, resume_idx)."""
    total      = len(gcode_lines)
    resume_idx = max(0, min(total, int(checkpoint.last_safe_stroke_line)))
    if checkpoint.last_acked_line >= 0 and resume_idx > checkpoint.last_acked_line:
        resume_idx = max(0, min(total, int(checkpoint.last_acked_line)))

    rx, ry = _find_resume_xy(checkpoint, gcode_lines, resume_idx)
    preamble = [
        "; --- PlotterSlicer Safe Resume Preamble ---",
        checkpoint.units,
        "G90",
        f"G1 Z{checkpoint.pen_up_z:.2f} F{checkpoint.feed_z:.0f}",
        "G28 X Y",
        f"G0 X{rx:.3f} Y{ry:.3f} F{checkpoint.feed_travel:.0f}",
    ]
    if confirm_z:
        preamble.append(MARKER_INITIAL_Z)
    preamble.append(f"G1 Z{checkpoint.pen_down_z:.2f} F{checkpoint.feed_z:.0f}")
    if checkpoint.positioning == "G91":
        preamble.append("G91")

    tail = [ln for ln in gcode_lines[resume_idx:] if ln.strip() != MARKER_INITIAL_Z]
    return preamble + tail, resume_idx


class PlotCheckpointManager:
    """Manages last_job.gcode and throttled last_job_checkpoint.json persistence."""

    def __init__(
        self,
        base_dir: Optional[Path] = None,
        flush_every_lines: int = 50,
        flush_interval_sec: float = 1.5,
    ):
        self.base_dir           = Path(base_dir) if base_dir is not None else get_user_data_dir()
        self.job_path           = self.base_dir / "last_job.gcode"
        self.checkpoint_path    = self.base_dir / "last_job_checkpoint.json"
        self.flush_every_lines  = max(1, int(flush_every_lines))
        self.flush_interval_sec = max(0.2, float(flush_interval_sec))

        self.checkpoint         = PlotCheckpoint()
        self.tracker            = ModalStateTracker()
        self._dirty_lines       = 0
        self._last_flush_t      = 0.0

    def start_job(
        self,
        source_name: str,
        gcode_lines: List[str],
        z_draw_mm: float = 1.4,
        z_travel_mm: float = 4.0,
        feed_z: float = 300.0,
    ) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        tmp_job = self.job_path.with_suffix(".gcode.tmp")
        tmp_job.write_text("\n".join(gcode_lines) + "\n", encoding="ascii", errors="ignore")
        tmp_job.replace(self.job_path)

        self.tracker    = ModalStateTracker(z_draw_mm=z_draw_mm, z_travel_mm=z_travel_mm, feed_z=feed_z)
        self.checkpoint = PlotCheckpoint(
            source_name=str(source_name or "plot.gcode"),
            total_lines=len(gcode_lines),
            last_acked_line=-1,
            last_safe_stroke_line=0,
            percent_complete=0.0,
            status="running",
            pen_up_z=float(z_travel_mm),
            pen_down_z=float(z_draw_mm),
            feed_z=float(feed_z),
        )
        self._dirty_lines = 0
        self.flush_now()

    def record_ack(self, line_idx: int, raw_line: str) -> None:
        self.tracker.advance(line_idx, raw_line)
        cp = self.checkpoint
        cp.last_acked_line       = max(cp.last_acked_line, int(line_idx))
        cp.last_safe_stroke_line = self.tracker.last_safe_stroke_line
        cp.units                 = self.tracker.units
        cp.positioning           = self.tracker.positioning
        cp.feed_draw             = self.tracker.feed_draw
        cp.feed_travel           = self.tracker.feed_travel
        cp.feed_z                = self.tracker.feed_z
        cp.pen_up_z              = self.tracker.pen_up_z
        cp.pen_down_z            = self.tracker.pen_down_z
        cp.last_x                = self.tracker.last_x
        cp.last_y                = self.tracker.last_y
        if cp.total_lines > 0:
            cp.percent_complete = round(min(100.0, 100.0 * (cp.last_acked_line + 1) / cp.total_lines), 2)

        self._dirty_lines += 1
        now = time.monotonic()
        if self._dirty_lines >= self.flush_every_lines or (now - self._last_flush_t) >= self.flush_interval_sec:
            self.flush_now()

    def mark_interrupted(self, error_message: str = "") -> None:
        self.checkpoint.status        = "interrupted"
        self.checkpoint.error_message = str(error_message or "")
        self.flush_now()

    def mark_completed(self) -> None:
        self.checkpoint.status           = "completed"
        self.checkpoint.percent_complete = 100.0
        self.checkpoint.error_message    = ""
        self.flush_now()

    def flush_now(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint.updated_at = datetime.now(timezone.utc).isoformat()
        tmp_cp = self.checkpoint_path.with_suffix(".json.tmp")
        tmp_cp.write_text(json.dumps(asdict(self.checkpoint), indent=2) + "\n", encoding="ascii")
        tmp_cp.replace(self.checkpoint_path)
        self._dirty_lines  = 0
        self._last_flush_t = time.monotonic()

    def load_interrupted(self) -> Optional[Tuple[PlotCheckpoint, List[str]]]:
        if not self.checkpoint_path.is_file() or not self.job_path.is_file():
            return None
        try:
            raw = json.loads(self.checkpoint_path.read_text(encoding="ascii"))
            if not isinstance(raw, dict):
                return None
            cp = PlotCheckpoint(**{k: raw[k] for k in asdict(PlotCheckpoint()) if k in raw})
            if cp.status not in ("interrupted", "running"):
                return None
            lines = self.job_path.read_text(encoding="ascii", errors="ignore").splitlines()
            if not lines or cp.total_lines <= 0:
                return None
            return cp, lines
        except Exception:
            return None
