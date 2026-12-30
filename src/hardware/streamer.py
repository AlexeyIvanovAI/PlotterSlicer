# @author Alexey Ivanov
"""Threaded Marlin G-code streamer with ok-handshake, pause/resume, pen-swap, and E-stop."""

from collections import deque
import errno
import os
import re
import socket
import sys
import threading
import time
from typing import List, Optional, Tuple

if sys.platform.startswith("linux"):
    import fcntl
    import termios
else:
    fcntl   = None
    termios = None

import serial
from PySide6.QtCore import QThread, Signal

from src.core.gcode import MARKER_INITIAL_Z, MARKER_PEN_SWAP

Z_DRAW_RE             = re.compile(r"^(G1\s+Z)([-+]?\d*\.?\d+)(.*)$")
_RE_RESEND            = re.compile(r"^(?:resend|rs)\s*:?\s*(\d+)", re.IGNORECASE)
BRIDGE_SOCKET_PATH    = "/tmp/plotter_bridge.sock"
PROGRESS_INTERVAL_SEC = 0.125  # throttle UI updates to ~8 Hz
SD_WINDOW_BYTES       = 96
_TRANSIENT_ERRNOS     = {errno.EINTR, errno.EAGAIN, errno.EWOULDBLOCK}
_RESET_PREFIXES       = ("echo:marlin", "echo:powerup", "grbl ")


def is_reset_banner(reply: str) -> bool:
    """Return True if reply looks like a Marlin/GRBL boot banner after an unexpected reset."""
    low = reply.strip().lower()
    if low in ("start", "grbl"):
        return True
    return any(low.startswith(p) for p in _RESET_PREFIXES)


def _is_transient_os_error(exc: BaseException) -> bool:
    """Return True for brief EINTR/EAGAIN/timeout spikes that are safe to retry."""
    if isinstance(exc, (TimeoutError, InterruptedError, BlockingIOError, socket.timeout)):
        return True
    if isinstance(exc, serial.SerialTimeoutException):
        return True
    return isinstance(exc, OSError) and exc.errno in _TRANSIENT_ERRNOS


class _BridgeTransport:
    """File-like Unix socket transport talking to printer-listener's single-owner serial bridge."""

    def __init__(self, sock_path: str = BRIDGE_SOCKET_PATH, timeout: float = 0.4):
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(timeout)
        self._sock.connect(sock_path)
        self._buf    = b""
        self.is_open = True

    def write(self, data: bytes) -> int:
        for attempt in range(3):
            try:
                self._sock.sendall(data)
                return len(data)
            except OSError as exc:
                if _is_transient_os_error(exc) and attempt < 2:
                    time.sleep(0.01)
                    continue
                raise
        return 0

    def flush(self) -> None:
        return

    def readline(self) -> bytes:
        while b"\n" not in self._buf:
            try:
                chunk = self._sock.recv(1024)
            except (socket.timeout, TimeoutError):
                return b""
            except OSError as exc:
                if _is_transient_os_error(exc):
                    return b""
                raise
            if not chunk:
                self.is_open = False
                break
            self._buf += chunk
        if b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            return line + b"\n"
        out, self._buf = self._buf, b""
        return out

    def drain_input(self) -> None:
        """Read and discard any stale bytes already queued on the bridge socket."""
        prev_timeout = self._sock.gettimeout()
        self._sock.settimeout(0.02)
        try:
            for _ in range(32):
                try:
                    chunk = self._sock.recv(4096)
                except (socket.timeout, TimeoutError, BlockingIOError):
                    break
                if not chunk:
                    break
        except OSError:
            pass
        finally:
            self._sock.settimeout(prev_timeout)
        self._buf = b""

    def close(self) -> None:
        self.is_open = False
        try:
            self._sock.close()
        except OSError:
            pass


class GCodeStreamer(QThread):
    """Streams G-code lines to a Marlin printer on a background QThread."""

    progress_changed = Signal(int, int)          # current_line, total_lines
    log_message = Signal(str)
    state_changed = Signal(str)                  # idle, running, paused, finished, error
    initial_z_pause = Signal(float)              # current z_draw
    pen_swap_pause = Signal(str, str, float)     # hex_color, layer_name, current z_draw
    finished_ok = Signal()
    failed = Signal(str)
    sd_detached = Signal(str)

    def __init__(
        self,
        port: str,
        baud_rate: int,
        gcode_lines: List[str],
        z_draw_mm: float,
        z_travel_mm: float,
        feed_z: int = 300,
        checkpoint_mgr=None,
        line_offset: int = 0,
        preamble_len: int = 0,
        mode: str = "usb_stream",
        sd_filename: str = "PLOT01.GCO",
        skip_upload: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.port = port
        self.baud_rate = baud_rate
        self.gcode_lines = list(gcode_lines)
        self.original_z_draw = z_draw_mm
        self.current_z_draw = z_draw_mm
        self.z_travel_mm = z_travel_mm
        self.feed_z = feed_z
        self.checkpoint_mgr = checkpoint_mgr
        self.line_offset = max(0, int(line_offset))
        self.preamble_len = max(0, int(preamble_len))
        # TODO: SD card workflow disabled for now; route all jobs through direct serial streaming.
        self.mode = "usb_stream"
        self.sd_filename = sd_filename or "PLOT01.GCO"
        self.skip_upload = bool(skip_upload)

        self._ser: Optional[serial.Serial] = None
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = not paused
        self._modal_event = threading.Event()
        self._modal_event.set()
        self._cancel_requested = False
        self._estop_requested = False
        self._sd_pending_cmd: Optional[str] = None
        self._sd_printing_started = False

    def request_pause(self) -> None:
        # TODO: SD card workflow disabled for now
        # if self.mode == "sd_print":
        #     self._sd_pending_cmd = "pause"
        #     self.state_changed.emit("paused")
        #     self.log_message.emit("SD pause (M25) requested.")
        #     return
        self._pause_event.clear()
        if self.checkpoint_mgr is not None:
            self.checkpoint_mgr.flush_now()
        self.state_changed.emit("paused")
        self.log_message.emit("Paused by user.")

    def request_resume(self) -> None:
        # TODO: SD card workflow disabled for now
        # if self.mode == "sd_print":
        #     self._sd_pending_cmd = "resume"
        #     self.state_changed.emit("running")
        #     self.log_message.emit("SD resume (M24) requested.")
        #     return
        self._pause_event.set()
        self._modal_event.set()
        self.state_changed.emit("running")
        self.log_message.emit("Resumed.")

    def continue_from_modal(self, new_z_draw: Optional[float] = None) -> None:
        if new_z_draw is not None:
            self.current_z_draw = float(new_z_draw)
        self._modal_event.set()
        self.state_changed.emit("running")

    def request_cancel(self) -> None:
        self._cancel_requested = True
        self._pause_event.set()
        self._modal_event.set()

    def emergency_stop(self) -> None:
        """Immediately send M112 emergency stop and abort streaming."""
        self._estop_requested = True
        self._cancel_requested = True
        self._pause_event.set()
        self._modal_event.set()
        with self._lock:
            if self._ser and self._ser.is_open:
                try:
                    self._ser.write(b"M112\n")
                    self._ser.flush()
                except Exception:
                    pass
        self.log_message.emit("EMERGENCY STOP (M112) sent.")

    def send_test_z(self, target_z: float) -> None:
        """Send a live Z move while paused in a modal dialog and wait for ok."""
        cmd = f"G1 Z{target_z:.2f} F{self.feed_z}"
        self.log_message.emit(f"Test Z move: {cmd}")
        if not self._send_and_wait_ok(cmd):
            self.log_message.emit("Test Z move failed or interrupted.")
            return
        self._send_and_wait_ok("M400")

    def _read_reply(self) -> Optional[str]:
        try:
            with self._lock:
                if not self._ser or not self._ser.is_open:
                    return None
                raw = self._ser.readline()
        except (serial.SerialException, TimeoutError, OSError) as exc:
            if _is_transient_os_error(exc):
                return ""
            self.log_message.emit(f"Serial read error: {exc}")
            return None
        if not raw:
            return ""
        return raw.decode("ascii", errors="ignore").strip()

    def _write_once(self, payload: bytes) -> bool:
        with self._lock:
            if not self._ser or not self._ser.is_open:
                return False
            self._ser.write(payload)
            self._ser.flush()
        return True

    def _write_command(self, clean_cmd: str) -> bool:
        payload = (clean_cmd + "\n").encode("ascii")
        for attempt in range(3):
            try:
                return self._write_once(payload)
            except (serial.SerialException, TimeoutError, OSError) as exc:
                if _is_transient_os_error(exc) and attempt < 2:
                    time.sleep(0.02)
                    continue
                self.log_message.emit(f"Serial write error on '{clean_cmd}': {exc}")
                return False
        return False

    def _send_and_wait_ok(self, cmd: str, wait_timeout: float = 25.0) -> bool:
        clean_cmd = cmd.strip()
        if not clean_cmd:
            return True
        if not self._write_command(clean_cmd):
            return False

        deadline = time.monotonic() + wait_timeout
        while not self._estop_requested:
            if self._cancel_requested:
                return False
            reply = self._read_reply()
            if reply is None:
                self.log_message.emit(f"Serial closed while waiting for ok on: {clean_cmd}")
                return False
            if not reply:
                if time.monotonic() >= deadline:
                    self.log_message.emit(f"Timeout ({wait_timeout:.0f}s) waiting for ok on: {clean_cmd}")
                    return False
                continue

            low = reply.lower()
            if low.startswith("ok"):
                return True
            if "busy" in low:
                deadline = time.monotonic() + wait_timeout
                continue
            if is_reset_banner(reply):
                self.log_message.emit(f"Printer reset detected mid-plot ('{reply}') while waiting for: {clean_cmd}")
                return False
            if low.startswith("error") or low.startswith("!!"):
                self.log_message.emit(f"Printer error on '{clean_cmd}': {reply}")
                return False
        return False

    def _send_and_collect(self, cmd: str, wait_timeout: float = 8.0) -> Tuple[bool, List[str]]:
        """Send one command, log raw Marlin replies, and return (got_ok, reply_lines)."""
        clean_cmd = cmd.strip()
        if not clean_cmd:
            return True, []
        if not self._write_command(clean_cmd):
            return False, []

        replies: List[str] = []
        deadline = time.monotonic() + wait_timeout
        while not self._estop_requested:
            if self._cancel_requested:
                return False, replies
            reply = self._read_reply()
            if reply is None:
                self.log_message.emit(f"Serial closed while waiting for ok on: {clean_cmd}")
                return False, replies
            if not reply:
                if time.monotonic() >= deadline:
                    self.log_message.emit(f"Timeout ({wait_timeout:.0f}s) waiting for ok on: {clean_cmd}")
                    return False, replies
                continue

            self.log_message.emit(f"[{clean_cmd}] <- {reply}")
            replies.append(reply)
            low = reply.lower()
            if low.startswith("ok"):
                return True, replies
            if "busy" in low:
                deadline = time.monotonic() + wait_timeout
                continue
            if is_reset_banner(reply):
                self.log_message.emit(f"Printer reset detected ('{reply}') while waiting for: {clean_cmd}")
                return False, replies
            if low.startswith("error") or low.startswith("!!"):
                return False, replies
        return False, replies

    def _rewrite_z_draw_if_adjusted(self, line: str) -> str:
        if abs(self.current_z_draw - self.original_z_draw) < 1e-4:
            return line
        match = Z_DRAW_RE.match(line)
        if not match:
            return line
        val = float(match.group(2))
        if abs(val - self.original_z_draw) < 0.01:
            return f"{match.group(1)}{self.current_z_draw:.2f}{match.group(3)}"
        return line

    def _wait_event(self, ev: threading.Event) -> None:
        while not ev.is_set() and not self._cancel_requested:
            time.sleep(0.05)

    def _handle_marker(self, stripped: str) -> bool:
        if stripped == MARKER_INITIAL_Z:
            self._modal_event.clear()
            self.state_changed.emit("paused")
            self.log_message.emit("Waiting for initial pen height adjustment...")
            self.initial_z_pause.emit(self.current_z_draw)
            self._wait_event(self._modal_event)
            return True

        is_swap = stripped.startswith(MARKER_PEN_SWAP) or stripped.startswith("; COLOUR_SWAP")
        if not is_swap:
            return False

        if stripped.startswith(MARKER_PEN_SWAP):
            parts      = stripped.split("|")
            hex_color  = parts[1] if len(parts) > 1 else "#000000"
            layer_name = parts[2] if len(parts) > 2 else "Next Pen"
        else:
            hex_color  = "#000000"
            layer_name = stripped[len("; COLOUR_SWAP"):].strip() or "Next Pen"

        self._modal_event.clear()
        self.state_changed.emit("paused")
        self.log_message.emit(f"Pen swap pause: load {layer_name} ({hex_color})")
        self.pen_swap_pause.emit(hex_color, layer_name, self.current_z_draw)
        self._wait_event(self._modal_event)
        if not self._cancel_requested and not self._estop_requested:
            self._send_and_wait_ok(f"G1 Z{self.z_travel_mm:.2f} F{self.feed_z}")
        return True

    def _process_line(self, raw_line: str) -> bool:
        self._wait_event(self._pause_event)
        if self._cancel_requested: return False

        stripped = raw_line.strip()
        if not stripped: return True
        if self._handle_marker(stripped): return not self._cancel_requested

        cmd = stripped.split(";", 1)[0].strip()
        if not cmd: return True

        cmd = self._rewrite_z_draw_if_adjusted(cmd)
        return self._send_and_wait_ok(cmd)

    @staticmethod
    def _disable_hupcl(ser: Optional[serial.Serial], port: str = "", log_fn=None) -> None:
        if ser is None or termios is None:
            return
        try:
            fd = ser.fileno()
            if fcntl is not None and hasattr(termios, "TIOCEXCL"):
                fcntl.ioctl(fd, termios.TIOCEXCL)
                if log_fn is not None and port:
                    log_fn(f"Exclusive lock (TIOCEXCL) acquired on {port}")
            attrs    = termios.tcgetattr(fd)
            attrs[2] = attrs[2] & ~termios.HUPCL
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        except (termios.error, OSError):
            pass

    def _open_serial(self) -> serial.Serial:
        """Open serial with exclusive=True, TIOCEXCL lock, and no DTR/RTS/flow control."""
        ser           = serial.Serial()
        ser.port      = self.port
        ser.baudrate  = self.baud_rate
        ser.timeout   = 0.4
        ser.xonxoff   = False
        ser.rtscts    = False
        ser.dsrdtr    = False
        ser.exclusive = True
        ser.dtr       = False
        ser.rts       = False
        ser.open()

        self._disable_hupcl(ser, self.port, self.log_message.emit)
        ser.dtr = False
        ser.rts = False
        return ser

    def _open_transport(self):
        """Prefer Linux printer-listener Unix socket bridge; fall back to direct serial."""
        has_unix = sys.platform.startswith("linux") and hasattr(socket, "AF_UNIX")
        if has_unix and os.path.exists(BRIDGE_SOCKET_PATH):
            try:
                transport = _BridgeTransport(BRIDGE_SOCKET_PATH, timeout=0.4)
                self.log_message.emit(f"Connected via serial bridge ({BRIDGE_SOCKET_PATH}).")
                return transport, True
            except OSError:
                pass
        return self._open_serial(), False

    def _drain_boot_banner(self) -> bool:
        start_t   = time.monotonic()
        last_rx_t = start_t
        while time.monotonic() - start_t < 3.0:
            if self._cancel_requested or self._estop_requested:
                return False
            reply = self._read_reply()
            if reply:
                last_rx_t = time.monotonic()
                continue
            if time.monotonic() - start_t >= 1.5 and time.monotonic() - last_rx_t >= 0.6:
                break
        return True

    def _drain_pending_input(self) -> None:
        """Drain any unread bytes already buffered by serial or bridge transport."""
        if self._ser is None:
            return
        if hasattr(self._ser, "drain_input"):
            self._ser.drain_input()
            return
        for reset_fn in ("reset_input_buffer", "reset_output_buffer"):
            fn = getattr(self._ser, reset_fn, None)
            if callable(fn):
                try:
                    fn()
                except (serial.SerialException, OSError):
                    pass
        waiting = getattr(self._ser, "in_waiting", 0)
        if not isinstance(waiting, int) or waiting <= 0:
            return
        for _ in range(64):
            waiting = getattr(self._ser, "in_waiting", 0)
            if not isinstance(waiting, int) or waiting <= 0:
                break
            if self._read_reply() is None:
                break

    def _wait_for_printer_ready(self, via_bridge: bool = False) -> bool:
        """Drain Marlin boot banner (direct open only) and verify live M115 -> ok handshake."""
        self._drain_pending_input()
        if not via_bridge and not self._drain_boot_banner():
            return False

        for attempt in range(1, 4):
            if self._cancel_requested or self._estop_requested:
                return False
            self._drain_pending_input()
            if self._send_and_wait_ok("M115", wait_timeout=5.0):
                self._drain_pending_input()
                return True
            self.log_message.emit(f"Handshake attempt {attempt}/3 did not get 'ok'; retrying...")
        return False

    def _close_serial(self) -> None:
        with self._lock:
            if not self._ser: return
            if self._ser.is_open:
                try:
                    self._ser.close()
                except Exception:
                    pass
            self._ser = None

    def _maybe_emit_progress(self, idx: int, total: int, last_t: float) -> float:
        now = time.monotonic()
        if idx == 1 or idx == total or (now - last_t) >= PROGRESS_INTERVAL_SEC:
            self.progress_changed.emit(idx, total)
            return now
        return last_t

    def _record_line_ack(self, idx0: int, raw_line: str) -> None:
        if self.checkpoint_mgr is None or idx0 < self.preamble_len:
            return
        orig_idx = self.line_offset + (idx0 - self.preamble_len)
        self.checkpoint_mgr.record_ack(orig_idx, raw_line)

    def _stream_lines(self) -> bool:
        total           = len(self.gcode_lines)
        last_progress_t = 0.0
        for idx0, raw_line in enumerate(self.gcode_lines):
            if self._cancel_requested:
                return True
            if not self._process_line(raw_line):
                return self._cancel_requested or self._estop_requested
            self._record_line_ack(idx0, raw_line)
            last_progress_t = self._maybe_emit_progress(idx0 + 1, total, last_progress_t)
        return True

    def _finalize_stream(self, stream_ok: bool) -> None:
        if self._cancel_requested and not self._estop_requested:
            self._send_and_wait_ok(f"G1 Z{self.z_travel_mm:.2f} F{self.feed_z}")
            if self.checkpoint_mgr is not None:
                self.checkpoint_mgr.mark_interrupted("Cancelled by user.")
            self.log_message.emit("Plot cancelled and pen lifted.")
            self.state_changed.emit("idle")
            return
        if self._estop_requested:
            if self.checkpoint_mgr is not None:
                self.checkpoint_mgr.mark_interrupted("Emergency stop (M112).")
            self.state_changed.emit("error")
            return
        if not stream_ok:
            msg = "Serial communication failed during plot."
            if self.checkpoint_mgr is not None:
                self.checkpoint_mgr.mark_interrupted(msg)
            self.state_changed.emit("error")
            self.failed.emit(msg)
            return
        if self.checkpoint_mgr is not None:
            self.checkpoint_mgr.mark_completed()
        self.log_message.emit("Plot finished.")
        self.state_changed.emit("finished")
        self.finished_ok.emit()

    # TODO: SD card workflow disabled for now
#     def _query_m27_status(self) -> Optional[str]:
#         if not self._write_command("M27"):
#             return None
#         deadline = time.monotonic() + 4.0
#         status_line = ""
#         while not self._estop_requested and time.monotonic() < deadline:
#             reply = self._read_reply()
#             if reply is None:
#                 return None
#             if not reply:
#                 continue
#             low = reply.lower()
#             if "sd printing byte" in low or "not sd printing" in low:
#                 status_line = reply
#             if low.startswith("ok"):
#                 return status_line or "ok"
#         return status_line or "ok"
#
#     def _service_sd_pending_cmd(self) -> None:
#         cmd = self._sd_pending_cmd
#         if not cmd:
#             return
#         self._sd_pending_cmd = None
#         if cmd == "pause":
#             self._send_and_wait_ok("M25", wait_timeout=6.0)
#             self._send_and_wait_ok(f"G1 Z{self.z_travel_mm:.2f} F{self.feed_z}", wait_timeout=6.0)
#         elif cmd == "resume":
#             self._send_and_wait_ok("M24", wait_timeout=6.0)
#
#     def _cancel_sd_print(self) -> None:
#         if not self._send_and_wait_ok("M524", wait_timeout=5.0):
#             self._send_and_wait_ok("M25", wait_timeout=5.0)
#         self._send_and_wait_ok(f"G1 Z{self.z_travel_mm:.2f} F{self.feed_z}", wait_timeout=6.0)
#         self.log_message.emit("SD print cancelled and pen lifted.")
#         self.state_changed.emit("idle")
#
#     def _init_sd_card(self) -> None:
#         ok, replies = self._send_and_collect("M21", wait_timeout=8.0)
#         joined = "\n".join(replies).lower()
#         if "volume.init failed" in joined:
#             raise RuntimeError("SD card volume init failed - check MBR/FAT32 format and reseat card")
#         failed_markers = ("sd init fail", "no sd card", "card init fail", "error")
#         if not ok or any(marker in joined for marker in failed_markers):
#             raise RuntimeError(
#                 "SD card not detected by printer - insert card into mainboard slot and power-cycle printer"
#             )
#
#     def _open_sd_file_for_write(self) -> None:
#         cmd = f"M28 {self.sd_filename}"
#         ok, replies = self._send_and_collect(cmd, wait_timeout=8.0)
#         joined = "\n".join(replies).lower()
#         has_confirm = ("writing to file:" in joined) or ("now fresh file:" in joined)
#         has_fail = ("open failed" in joined) or ("error" in joined)
#         if not ok or has_fail or not has_confirm:
#             raise RuntimeError(
#                 f"Could not open SD file for writing ({cmd}): printer did not confirm 'Writing to file:'."
#             )
#
#     def _close_sd_file_after_write(self) -> None:
#         ok, replies = self._send_and_collect("M29", wait_timeout=10.0)
#         joined = "\n".join(replies).lower()
#         if not ok or ("done saving file" not in joined):
#             raise RuntimeError(f"Failed closing SD file (M29 did not confirm 'Done saving file.'): {replies}")
#
#     def _select_sd_file(self) -> None:
#         cmd = f"M23 {self.sd_filename}"
#         ok, replies = self._send_and_collect(cmd, wait_timeout=8.0)
#         joined = "\n".join(replies).lower()
#         has_confirm = "file opened:" in joined
#         has_fail = ("open failed" in joined) or ("file not found" in joined) or ("error" in joined)
#         if not ok or has_fail or not has_confirm:
#             raise RuntimeError(f"Failed selecting SD file ({cmd} did not confirm 'File opened.'): {replies}")
#
#     @staticmethod
#     def _parse_resend_line(reply: str) -> Optional[int]:
#         match = _RE_RESEND.match(reply.strip())
#         if match:
#             return int(match.group(1))
#         return None
#
#     def _drain_until_ok(self, wait_timeout: float = 4.0) -> bool:
#         deadline = time.monotonic() + wait_timeout
#         while not self._estop_requested and time.monotonic() < deadline:
#             if self._cancel_requested:
#                 return False
#             reply = self._read_reply()
#             if reply is None:
#                 return False
#             if reply.strip().lower().startswith("ok"):
#                 return True
#         return False
#
#     def _fill_sd_window(
#         self,
#         packets: List[str],
#         cursor: int,
#         in_flight: deque,
#         in_flight_bytes: int,
#     ) -> Tuple[bool, int, int]:
#         total = len(packets)
#         while cursor < total:
#             pkt = packets[cursor]
#             pkt_bytes = len(pkt) + 1
#             if in_flight and (in_flight_bytes + pkt_bytes > SD_WINDOW_BYTES):
#                 break
#             if not self._write_command(pkt):
#                 return False, cursor, in_flight_bytes
#             in_flight.append((cursor, pkt_bytes))
#             in_flight_bytes += pkt_bytes
#             cursor += 1
#         return True, cursor, in_flight_bytes
#
#     def _stream_sd_window(self, packets: List[str]) -> bool:
#         """Stream checksummed lines using a 96-byte sliding window with Resend:N recovery."""
#         total = len(packets)
#         cursor = 0
#         acked_count = 0
#         in_flight: deque = deque()
#         in_flight_bytes = 0
#         last_t = 0.0
#         deadline = time.monotonic() + 10.0
#
#         while cursor < total or in_flight:
#             if self._cancel_requested or self._estop_requested:
#                 self._send_and_collect("M29", wait_timeout=8.0)
#                 return False
#             ok_fill, cursor, in_flight_bytes = self._fill_sd_window(
#                 packets, cursor, in_flight, in_flight_bytes
#             )
#             if not ok_fill:
#                 return False
#
#             reply = self._read_reply()
#             if reply is None:
#                 self.log_message.emit("Serial closed during SD upload.")
#                 return False
#             if not reply:
#                 if time.monotonic() >= deadline:
#                     self.log_message.emit("Timeout (10s) waiting for ok during SD upload.")
#                     return False
#                 continue
#
#             deadline = time.monotonic() + 10.0
#             resend_num = self._parse_resend_line(reply)
#             if resend_num is not None:
#                 self.log_message.emit(f"SD upload resend requested from line {resend_num}.")
#                 self._drain_until_ok(wait_timeout=4.0)
#                 in_flight.clear()
#                 in_flight_bytes = 0
#                 cursor = max(0, min(total, resend_num - 1))
#                 continue
#
#             low = reply.lower()
#             if low.startswith("ok"):
#                 if in_flight:
#                     done_idx, done_bytes = in_flight.popleft()
#                     in_flight_bytes = max(0, in_flight_bytes - done_bytes)
#                     acked_count = max(acked_count, done_idx + 1)
#                     last_t = self._maybe_emit_progress(acked_count, total, last_t)
#                 continue
#             if "busy" in low:
#                 continue
#             if is_reset_banner(reply):
#                 self.log_message.emit(f"Printer reset detected during SD upload ('{reply}').")
#                 return False
#             if low.startswith("error") or low.startswith("!!"):
#                 if not ("resend" in low or "line number" in low or "checksum" in low):
#                     self.log_message.emit(f"Printer error during SD upload: {reply}")
#                     return False
#         return True
#
#     def _upload_to_sd(self) -> bool:
#         from src.hardware.sd_card import format_marlin_checksum_line, prepare_sd_upload_lines
#
#         lines = prepare_sd_upload_lines(self.gcode_lines)
#         self._init_sd_card()
#         self._open_sd_file_for_write()
#
#         total = len(lines)
#         self.log_message.emit(f"Uploading {total} minified lines to SD as {self.sd_filename} (96B window)...")
#         if not self._send_and_wait_ok(format_marlin_checksum_line(0, "M110 N0"), wait_timeout=8.0):
#             return False
#
#         packets = [format_marlin_checksum_line(idx, cmd) for idx, cmd in enumerate(lines, start=1)]
#         if not self._stream_sd_window(packets):
#             return False
#
#         self._close_sd_file_after_write()
#         return True
#
#     def _poll_sd_print(self) -> None:
#         from src.hardware.sd_card import parse_m27_progress
#
#         while not self._cancel_requested and not self._estop_requested:
#             self._service_sd_pending_cmd()
#             status = self._query_m27_status()
#             if status is None:
#                 msg = "USB disconnected - SD print is still running on the printer"
#                 self.log_message.emit(msg)
#                 self.state_changed.emit("idle")
#                 self.sd_detached.emit(msg)
#                 return
#             prog = parse_m27_progress(status)
#             if prog is not None and prog[1] > 0:
#                 self.progress_changed.emit(prog[0], prog[1])
#             elif "not sd printing" in status.lower():
#                 self.log_message.emit("SD print finished.")
#                 self.state_changed.emit("finished")
#                 self.finished_ok.emit()
#                 return
#             for _ in range(15):
#                 if self._cancel_requested or self._estop_requested or self._sd_pending_cmd:
#                     break
#                 time.sleep(0.2)
#
#         if self._cancel_requested and not self._estop_requested:
#             self._cancel_sd_print()
#         elif self._estop_requested:
#             self.state_changed.emit("error")
#
#     def _run_sd_print(self) -> None:
#         if self.skip_upload:
#             self._init_sd_card()
#         elif not self._upload_to_sd():
#             if self._cancel_requested and not self._estop_requested:
#                 self.log_message.emit("SD upload cancelled.")
#                 self.state_changed.emit("idle")
#             return
#         self._select_sd_file()
#         ok, replies = self._send_and_collect("M24", wait_timeout=8.0)
#         if not ok:
#             raise RuntimeError(f"Failed starting SD print (M24): {replies}")
#         self._sd_printing_started = True
#         self.log_message.emit(
#             f"SD print started ({self.sd_filename}). Safe to unplug USB or launch other apps."
#         )
#         self._poll_sd_print()
#
    def run(self) -> None:
        self.state_changed.emit("running")
        self.log_message.emit(f"Connecting to {self.port} @ {self.baud_rate} ({len(self.gcode_lines)} lines)...")

        try:
            self._ser, via_bridge = self._open_transport()
            if not self._wait_for_printer_ready(via_bridge=via_bridge):
                raise RuntimeError("Printer did not respond to M115 startup handshake.")
            # TODO: SD card workflow disabled for now; always use direct serial streaming.
            self.log_message.emit("Connected (M115 ok). Starting plot...")
            stream_ok = self._stream_lines()
            self._finalize_stream(stream_ok)
        except Exception as exc:
            if self.checkpoint_mgr is not None:
                self.checkpoint_mgr.mark_interrupted(str(exc))
            self.log_message.emit(f"Serial error: {exc}")
            self.state_changed.emit("error")
            self.failed.emit(str(exc))
        finally:
            self._close_serial()


# TODO: SD card workflow disabled for now
# class SdListWorker(QThread):
#     """Briefly queries M21 + M20 on a background thread to list SD card G-code files."""
#
#     files_ready = Signal(list)
#     log_message = Signal(str)
#     failed      = Signal(str)
#
#     def __init__(self, port: str, baud_rate: int, parent=None):
#         super().__init__(parent)
#         self.port      = port
#         self.baud_rate = baud_rate
#
#     def run(self) -> None:
#         from src.hardware.sd_card import parse_m20_file_list
#
#         helper = GCodeStreamer(self.port, self.baud_rate, [], 0.0, 0.0, mode="sd_print")
#         helper.log_message.connect(self.log_message.emit)
#         try:
#             helper._ser, via_bridge = helper._open_transport()
#             if not helper._wait_for_printer_ready(via_bridge=via_bridge):
#                 raise RuntimeError("Printer did not respond to M115 handshake.")
#             helper._init_sd_card()
#             ok, replies = helper._send_and_collect("M20", wait_timeout=8.0)
#             if not ok:
#                 raise RuntimeError(f"Failed listing SD files (M20): {replies}")
#             files = parse_m20_file_list(replies)
#             self.log_message.emit(f"Found {len(files)} G-code file(s) on SD card.")
#             self.files_ready.emit(files)
#         except Exception as exc:
#             self.log_message.emit(f"SD list error: {exc}")
#             self.failed.emit(str(exc))
#         finally:
#             helper._close_serial()
