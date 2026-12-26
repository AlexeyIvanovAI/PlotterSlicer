#!/usr/bin/env python3
# @author Alexey Ivanov
"""PlotterSlicer - Open-source 2D pen plotter slicer (GNU GPLv3).

Boots the Qt6 application, shows the dark-mode OrcaSlicer-style window
(Slicer + Calibration tabs, 2D bed canvas, and USB printer dock), and
optionally loads an SVG or image path passed on the command line.
"""

import sys
import traceback

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from src.core.paths import resource_path
from src.ui.main_window import MainWindow


def _install_exception_hook(window: MainWindow) -> None:
    """Log uncaught Python exceptions cleanly to stderr and Printer Log instead of silent crash."""
    def _hook(exc_type, exc_val, exc_tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        sys.stderr.write(text)
        try:
            window.printer_panel.append_log(f"Uncaught error: {exc_type.__name__}: {exc_val}")
        except Exception:
            pass

    sys.excepthook = _hook


# ---------- MAIN ----------
def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PlotterSlicer")
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("plotterslicer")

    icon_path = resource_path("assets/icons/plotterslicer.png")
    if icon_path.is_file():
        icon = QIcon(str(icon_path))
        app.setWindowIcon(icon)
    else:
        icon = QIcon()

    window = MainWindow()
    if not icon.isNull():
        window.setWindowIcon(icon)
    _install_exception_hook(window)
    window.show()

    # Load file immediately if launched with a path argument.
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
