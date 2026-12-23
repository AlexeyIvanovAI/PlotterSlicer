#!/usr/bin/env python3
# @author Alexey Ivanov
"""PlotterSlicer - Open-source 2D pen plotter slicer (GNU GPLv3).

Boots the Qt6 application, shows the dark-mode OrcaSlicer-style window
(Slicer + Calibration tabs, 2D bed canvas, and USB printer dock), and
optionally loads an SVG or image path passed on the command line.
"""

import sys

from PySide6.QtWidgets import QApplication

from src.ui.main_window import MainWindow


# ---------- MAIN ----------
def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PlotterSlicer")

    window = MainWindow()
    window.show()

    # Load file immediately if launched with a path argument.
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
