#!/usr/bin/env python3
# @author Alexey Ivanov
"""PlotterSlicer - Open-source 2D pen plotter slicer (GNU GPLv3).

Boots the Qt6 application, shows the dark-mode OrcaSlicer-style window
(Slicer + Calibration tabs, 2D bed canvas, and USB printer dock), and
optionally loads an SVG or image path passed on the command line.
"""

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from src.core.crash_logger import CrashLogger
from src.core.paths import resource_path
from src.ui.main_window import MainWindow


# ---------- MAIN ----------
def main() -> int:
    crash_logger = CrashLogger()
    crash_logger.install()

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
    crash_logger.set_ui_callback(window.printer_panel.append_log)
    window.show()

    # Load file immediately if launched with a path argument.
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])

    try:
        return app.exec()
    finally:
        crash_logger.uninstall()


if __name__ == "__main__":
    raise SystemExit(main())
