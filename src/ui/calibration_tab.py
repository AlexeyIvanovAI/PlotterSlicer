# @author Alexey Ivanov
"""Calibration tab sidebar panel for selecting, previewing, and running tests."""

from typing import Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.slicer.calibration import CALIBRATION_SPECS


class CalibrationPanel(QWidget):
    """Left sidebar shown when the Calibration top tab is active."""

    test_selected = Signal(str)
    export_gcode_requested = Signal()
    speeds_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(295)
        self.setMaximumWidth(350)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Test selector list
        sel_box = QGroupBox("Calibration Tests")
        sel_layout = QVBoxLayout(sel_box)
        self.test_list = QListWidget()
        for spec in CALIBRATION_SPECS:
            item = QListWidgetItem(spec.title)
            item.setData(256, spec.key)
            self.test_list.addItem(item)
        self.test_list.setMaximumHeight(130)
        self.test_list.currentRowChanged.connect(self._on_row_changed)
        sel_layout.addWidget(self.test_list)
        root.addWidget(sel_box)

        # Speed test feedrate controls
        self.speed_box = QGroupBox("Speed Test Feedrates (F)")
        speed_form = QFormLayout(self.speed_box)
        self.sp_low = self._speed_spin(1500)
        self.sp_mid = self._speed_spin(2500)
        self.sp_high = self._speed_spin(4000)
        speed_form.addRow("Track 1 (Slow):", self.sp_low)
        speed_form.addRow("Track 2 (Mid):", self.sp_mid)
        speed_form.addRow("Track 3 (Fast):", self.sp_high)
        self.speed_box.setVisible(False)
        root.addWidget(self.speed_box)

        # Reading guide box
        guide_box = QGroupBox("How To Read This Test")
        guide_layout = QVBoxLayout(guide_box)
        self.guide_label = QLabel("")
        self.guide_label.setWordWrap(True)
        guide_layout.addWidget(self.guide_label)
        root.addWidget(guide_box)

        # Action button
        btn_export = QPushButton("Export Calibration G-code")
        btn_export.clicked.connect(self.export_gcode_requested.emit)
        root.addWidget(btn_export)

        tip = QLabel(
            "Tip: Use the Printer panel on the right to stream this test directly "
            "to your printer. Global Z_DRAW and bed dimensions from the Slicer tab apply."
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #9AA4B2;")
        root.addWidget(tip)
        root.addStretch(1)

        self.test_list.setCurrentRow(0)

    def _speed_spin(self, val: int) -> QSpinBox:
        sb = QSpinBox()
        sb.setRange(300, 10000)
        sb.setSingleStep(250)
        sb.setValue(val)
        sb.valueChanged.connect(lambda _: self.speeds_changed.emit())
        return sb

    def current_test_key(self) -> str:
        item = self.test_list.currentItem()
        if item is None:
            return CALIBRATION_SPECS[0].key
        return str(item.data(256))

    def selected_speeds(self) -> Tuple[int, int, int]:
        return (self.sp_low.value(), self.sp_mid.value(), self.sp_high.value())

    def _on_row_changed(self, row: int) -> None:
        if not (0 <= row < len(CALIBRATION_SPECS)):
            return
        spec = CALIBRATION_SPECS[row]
        self.guide_label.setText(spec.guide)
        self.speed_box.setVisible(spec.key == "speed_backlash")
        self.test_selected.emit(spec.key)
