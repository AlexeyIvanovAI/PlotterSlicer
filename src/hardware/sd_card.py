# @author Alexey Ivanov
"""Marlin SD-card helpers: 8.3 filename sanitization, upload stripping, and M27 parsing."""

from pathlib import Path
import re
from typing import List, Optional, Tuple

_RE_NON_ALNUM = re.compile(r"[^A-Z0-9]")
_RE_M27       = re.compile(r"sd\s+printing\s+byte\s+(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def sanitize_8_3_filename(source_name: str, fallback: str = "PLOT01") -> str:
    """Convert any source filename into a Marlin-safe uppercase 8.3 .GCO name."""
    stem  = Path(source_name).stem.upper() if source_name else ""
    clean = _RE_NON_ALNUM.sub("", stem)[:8]
    if not clean:
        clean = _RE_NON_ALNUM.sub("", fallback.upper())[:8] or "PLOT01"
    return f"{clean}.GCO"


def prepare_sd_upload_lines(gcode_lines: List[str]) -> List[str]:
    """Strip comments, blank lines, and host-only pause markers for fast M28 SD upload."""
    out: List[str] = []
    for raw in gcode_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith(";;PLOTTER_"):
            continue
        cmd = stripped.split(";", 1)[0].strip()
        if cmd:
            out.append(cmd)
    return out


def parse_m27_progress(reply: str) -> Optional[Tuple[int, int]]:
    """Parse Marlin 'SD printing byte X/Y' into (done, total), or None."""
    m = _RE_M27.search(reply or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def format_marlin_checksum_line(line_num: int, cmd: str) -> str:
    """Wrap a G-code command with Marlin line number and XOR checksum."""
    body = f"N{line_num} {cmd}"
    checksum = 0
    for byte in body.encode("ascii"):
        checksum ^= byte
    return f"{body}*{checksum}"
