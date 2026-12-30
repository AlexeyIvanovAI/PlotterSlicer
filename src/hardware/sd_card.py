# TODO: SD card workflow disabled for now
# @author Alexey Ivanov
# """Marlin SD-card helpers: 8.3 filename sanitization, upload stripping, and M27 parsing."""
#
# from pathlib import Path
# import re
# from typing import List, Optional, Tuple
#
# _RE_NON_ALNUM = re.compile(r"[^A-Z0-9]")
# _RE_M27       = re.compile(r"sd\s+printing\s+byte\s+(\d+)\s*/\s*(\d+)", re.IGNORECASE)
#
#
# def sanitize_8_3_filename(source_name: str, fallback: str = "PLOT01") -> str:
#     """Convert any source filename into a Marlin-safe uppercase 8.3 .GCO name."""
#     stem  = Path(source_name).stem.upper() if source_name else ""
#     clean = _RE_NON_ALNUM.sub("", stem)[:8]
#     if not clean:
#         clean = _RE_NON_ALNUM.sub("", fallback.upper())[:8] or "PLOT01"
#     return f"{clean}.GCO"
#
#
# _RE_COORD = re.compile(r"\b([XYZIJ])([-+]?\d*\.?\d+)\b")
# _RE_FEED  = re.compile(r"\bF([-+]?\d*\.?\d+)\b")
#
#
# def _format_compact_number(raw_num: str) -> str:
#     """Format a number to at most 2 decimals with trailing zeros stripped."""
#     rounded = round(float(raw_num), 2)
#     if abs(rounded) < 1e-9:
#         return "0"
#     text = f"{rounded:.2f}".rstrip("0").rstrip(".")
#     return "0" if text == "-0" else text
#
#
# def _minify_gcode_line(cmd: str, last_feed: Optional[str]) -> Tuple[str, Optional[str]]:
#     """Trim XYZIJ to 2 decimals and drop redundant F feedrate when unchanged."""
#     trimmed = _RE_COORD.sub(lambda m: f"{m.group(1)}{_format_compact_number(m.group(2))}", cmd)
#     feed_match = _RE_FEED.search(trimmed)
#     if not feed_match:
#         return trimmed, last_feed
#     norm_feed = _format_compact_number(feed_match.group(1))
#     if last_feed == norm_feed:
#         without_f = _RE_FEED.sub("", trimmed)
#         return " ".join(without_f.split()), last_feed
#     return _RE_FEED.sub(f"F{norm_feed}", trimmed, count=1), norm_feed
#
#
# def prepare_sd_upload_lines(gcode_lines: List[str]) -> List[str]:
#     """Strip comments/markers and minify coordinates/feedrates for fast M28 SD upload."""
#     out: List[str] = []
#     last_feed: Optional[str] = None
#     for raw in gcode_lines:
#         stripped = raw.strip()
#         if not stripped or stripped.startswith(";;PLOTTER_"):
#             continue
#         cmd = stripped.split(";", 1)[0].strip()
#         if not cmd:
#             continue
#         compact, last_feed = _minify_gcode_line(cmd, last_feed)
#         if compact:
#             out.append(compact)
#     return out
#
#
# def parse_m27_progress(reply: str) -> Optional[Tuple[int, int]]:
#     """Parse Marlin 'SD printing byte X/Y' into (done, total), or None."""
#     m = _RE_M27.search(reply or "")
#     if not m:
#         return None
#     return int(m.group(1)), int(m.group(2))
#
#
# def parse_m20_file_list(replies: List[str]) -> List[str]:
#     """Extract .GCO/.GCODE filenames from Marlin M20 'Begin file list'..'End file list' output."""
#     files: List[str] = []
#     in_list = False
#     has_markers = any("begin file list" in ln.lower() for ln in replies)
#     for raw in replies:
#         line = raw.strip()
#         low = line.lower()
#         if low == "begin file list":
#             in_list = True
#             continue
#         if low == "end file list":
#             break
#         if has_markers and not in_list:
#             continue
#         if not line or low.startswith("ok"):
#             continue
#         parts = line.split()
#         name = " ".join(parts[:-1]) if len(parts) >= 2 and parts[-1].isdigit() else parts[0]
#         if name.lower().endswith((".gco", ".gcode")) and name not in files:
#             files.append(name)
#     return files
#
#
# def format_marlin_checksum_line(line_num: int, cmd: str) -> str:
#     """Wrap a G-code command with Marlin line number and XOR checksum."""
#     body = f"N{line_num} {cmd}"
#     checksum = 0
#     for byte in body.encode("ascii"):
#         checksum ^= byte
#     return f"{body}*{checksum}"
