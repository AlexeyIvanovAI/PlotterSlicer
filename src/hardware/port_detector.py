# @author Alexey Ivanov
"""Auto-detect connected USB-serial 3D printers and plotters."""

from dataclasses import dataclass
import sys
from typing import List

from serial.tools import list_ports

PRINTER_KEYWORDS = (
    "ch340",
    "ch341",
    "ftdi",
    "ft232",
    "cp210",
    "usb serial",
    "usbserial",
    "usbmodem",
    "arduino",
    "marlin",
    "ttyusb",
    "ttyacm",
    "cu.",
    "com",
)


@dataclass
class SerialPortInfo:
    device: str
    description: str
    hwid: str
    is_likely_printer: bool = False

    def display_label(self) -> str:
        tag = " [Printer]" if self.is_likely_printer else ""
        return f"{self.device} - {self.description}{tag}"


def detect_serial_ports() -> List[SerialPortInfo]:
    """Return available serial ports sorted with likely USB printers first."""
    results: List[SerialPortInfo] = []
    for p in list_ports.comports():
        if p.device.startswith("/dev/ttyS") and (not p.hwid or p.hwid.lower() == "n/a"):
            continue
        haystack = f"{p.device} {p.description} {p.manufacturer or ''} {p.hwid}".lower()
        likely = any(kw in haystack for kw in PRINTER_KEYWORDS)
        results.append(
            SerialPortInfo(
                device=p.device,
                description=p.description or "Serial Port",
                hwid=p.hwid or "",
                is_likely_printer=likely,
            )
        )
    results.sort(key=lambda item: (not item.is_likely_printer, item.device))
    return results


def default_port_placeholder() -> str:
    """Return a sensible platform-specific fallback serial port name."""
    if sys.platform.startswith("win"):
        return "COM3"
    if sys.platform == "darwin":
        return "/dev/cu.usbserial"
    return "/dev/ttyUSB0"
