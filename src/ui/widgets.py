# @author Alexey Ivanov
"""Reusable Qt6 composite widgets for PlotterSlicer."""

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QSlider,
    QSpinBox,
    QWidget,
)


class LabeledSliderSpinBox(QWidget):
    """Horizontal QSlider paired with a synced QSpinBox or QDoubleSpinBox."""

    value_committed = Signal(float)

    def __init__(
        self,
        minimum: float,
        maximum: float,
        value: float,
        decimals: int = 0,
        step: float = 1.0,
        suffix: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._decimals = max(0, int(decimals))
        self._scale    = 10 ** self._decimals

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setTracking(True)
        self.slider.setRange(int(round(minimum * self._scale)), int(round(maximum * self._scale)))
        self.slider.setValue(int(round(value * self._scale)))

        if self._decimals == 0:
            self.spin = QSpinBox()
            self.spin.setRange(int(round(minimum)), int(round(maximum)))
            self.spin.setSingleStep(max(1, int(round(step))))
            self.spin.setValue(int(round(value)))
        else:
            self.spin = QDoubleSpinBox()
            self.spin.setRange(float(minimum), float(maximum))
            self.spin.setSingleStep(float(step))
            self.spin.setDecimals(self._decimals)
            self.spin.setValue(float(value))

        self.spin.setKeyboardTracking(False)
        if suffix:
            self.spin.setSuffix(suffix)
        self.spin.setMinimumWidth(72)
        self.spin.setMaximumWidth(86)

        row.addWidget(self.slider, stretch=1)
        row.addWidget(self.spin)

        self.slider.valueChanged.connect(self._on_slider_changed)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.spin.valueChanged.connect(self._on_spin_changed)

    def _on_slider_changed(self, int_val: int) -> None:
        self.spin.blockSignals(True)
        if self._decimals == 0:
            self.spin.setValue(int(int_val))
        else:
            self.spin.setValue(float(int_val) / self._scale)
        self.spin.blockSignals(False)

    def _on_slider_released(self) -> None:
        self.value_committed.emit(self.value())

    def _on_spin_changed(self, val: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(float(val) * self._scale)))
        self.slider.blockSignals(False)
        self.value_committed.emit(float(val))

    def value(self) -> float:
        return float(self.spin.value())

    def int_value(self) -> int:
        return int(round(float(self.spin.value())))

    def setValue(self, val: float) -> None:
        self.slider.blockSignals(True)
        self.spin.blockSignals(True)
        self.slider.setValue(int(round(float(val) * self._scale)))
        if self._decimals == 0:
            self.spin.setValue(int(round(float(val))))
        else:
            self.spin.setValue(float(val))
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)

    def blockSignals(self, b: bool) -> bool:
        self.slider.blockSignals(b)
        self.spin.blockSignals(b)
        return super().blockSignals(b)
