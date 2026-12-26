# @author Alexey Ivanov
"""Threaded Marlin G-code streamer with ok-handshake, pause/resume, pen-swap, and E-stop."""

import os
import re
import socket
import sys
import threading
import time
from typing import List, Optional

if sys.platform.startswith("linux"):
    import termios
else:
    termios = None

import serial
from PySide6.QtCore import QThread, Signal

from src.core.gcode import MARKER_INITIAL_Z, MARKER_PEN_SWAP

Z_DRAW_RE          = re.compile(r"^(G1\s+Z)([-+]?\d*\.?\d+)(.*)$")
BRIDGE_SOCKET_PATH = "/tmp/plotter_bridge.sock"


class _BridgeTransport:
    """File-like Unix socket transport talking to printer-listener's single-owner serial bridge."""

    def __init__(self, sock_path: str = BRIDGE_SOCKET_PATH, timeout: float = 0.4):
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(timeout)
        self._sock.connect(sock_path)
        self._buf  = b""
        self.is_open = True

    def write(self, data: bytes) -> int:
        self._sock.sendall(data)
        return len(data)

    def flush(self) -> None:
        return

    def readline(self) -> bytes:
        while b"\n" not in self._buf:
            try:
                chunk = self._sock.recv(1024)
            except socket.timeout:
                return b""
            if not chunk:
                self.is_open = False
                break
            self._buf += chunk
        if b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            return line + b"\n"
        out, self._buf = self._buf, b""
        return out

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

    def __init__(
        self,
        port: str,
        baud_rate: int,
        gcode_lines: List[str],
        z_draw_mm: float,
        z_travel_mm: float,
        feed_z: int = 300,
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

        self._ser: Optional[serial.Serial] = None
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = not paused
        self._modal_event = threading.Event()
        self._modal_event.set()
        self._cancel_requested = False
        self._estop_requested = False

    def request_pause(self) -> None:
        self._pause_event.clear()
        self.state_changed.emit("paused")
        self.log_message.emit("Paused by user.")

    def request_resume(self) -> None:
        self._pause_event.set()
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
        with self._lock:
            if not self._ser or not self._ser.is_open:
                return None
            raw = self._ser.readline()
        if not raw:
            return ""
        return raw.decode("ascii", errors="ignore").strip()

    def _send_and_wait_ok(self, cmd: str, wait_timeout: float = 25.0) -> bool:
        clean_cmd = cmd.strip()
        if not clean_cmd:
            return True

        with self._lock:
            if not self._ser or not self._ser.is_open:
                return False
            self._ser.write((clean_cmd + "\n").encode("ascii"))
            self._ser.flush()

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
            if low.startswith("error") or low.startswith("!!"):
                self.log_message.emit(f"Printer error on '{clean_cmd}': {reply}")
                return False
        return False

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

        if stripped.startswith(MARKER_PEN_SWAP):
            parts      = stripped.split("|")
            hex_color  = parts[1] if len(parts) > 1 else "#000000"
            layer_name = parts[2] if len(parts) > 2 else "Next Pen"
            self._modal_event.clear()
            self.state_changed.emit("paused")
            self.log_message.emit(f"Pen swap pause: load {layer_name} ({hex_color})")
            self.pen_swap_pause.emit(hex_color, layer_name, self.current_z_draw)
            self._wait_event(self._modal_event)
            return True

        return False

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
    def _disable_hupcl(ser: serial.Serial) -> None:
        if termios is None:
            return
        try:
            fd       = ser.fileno()
            attrs    = termios.tcgetattr(fd)
            attrs[2] = attrs[2] & ~termios.HUPCL
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        except (termios.error, OSError):
            pass

    def _open_serial(self) -> serial.Serial:
        """Open serial without asserting DTR/RTS or hardware/software flow control."""
        ser          = serial.Serial()
        ser.port     = self.port
        ser.baudrate = self.baud_rate
        ser.timeout  = 0.4
        ser.xonxoff  = False
        ser.rtscts   = False
        ser.dsrdtr   = False
        ser.dtr      = False
        ser.rts      = False
        ser.open()

        self._disable_hupcl(ser)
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

    def _wait_for_printer_ready(self, via_bridge: bool = False) -> bool:
        """Drain Marlin boot banner (direct open only) and verify live M115 -> ok handshake."""
        if not via_bridge and not self._drain_boot_banner():
            return False

        for attempt in range(1, 4):
            if self._cancel_requested or self._estop_requested:
                return False
            if self._send_and_wait_ok("M115", wait_timeout=2.5):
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

    def run(self) -> None:
        total = len(self.gcode_lines)
        self.state_changed.emit("running")
        self.log_message.emit(f"Connecting to {self.port} @ {self.baud_rate}...")

        try:
            self._ser, via_bridge = self._open_transport()
            if not self._wait_for_printer_ready(via_bridge=via_bridge):
                raise RuntimeError("Printer did not respond to M115 startup handshake.")
            self.log_message.emit("Connected (M115 ok). Starting plot...")

            for idx, raw_line in enumerate(self.gcode_lines, start=1):
                if self._cancel_requested: break
                if not self._process_line(raw_line): break
                self.progress_changed.emit(idx, total)

            if self._cancel_requested and not self._estop_requested:
                self._send_and_wait_ok(f"G1 Z{self.z_travel_mm:.2f} F{self.feed_z}")
                self.log_message.emit("Plot cancelled and pen lifted.")
                self.state_changed.emit("idle")
            elif self._estop_requested:
                self.state_changed.emit("error")
            else:
                self.log_message.emit("Plot finished.")
                self.state_changed.emit("finished")
                self.finished_ok.emit()

        except Exception as exc:
            self.log_message.emit(f"Serial error: {exc}")
            self.state_changed.emit("error")
            self.failed.emit(str(exc))
        finally:
            self._close_serial()
