#!/usr/bin/env python3
"""PlotterSlicer - Open-source 2D pen plotter slicer (GNU GPLv3)."""

import sys

from PySide6.QtWidgets import QApplication

from src.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PlotterSlicer")
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
