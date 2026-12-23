# @author Alexey Ivanov
"""Modal dialog for initial Z_DRAW calibration and multi-colour pen swaps."""

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)


class PenSwapDialog(QDialog):
    """Prompts the user to adjust pen height or swap to the next pen colour."""

    def __init__(
        self,
        title: str,
        message: str,
        hex_color: str,
        current_z_draw: float,
        z_travel: float,
        on_test_z: Optional[Callable[[float], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(380)
        self._on_test_z = on_test_z
        self._z_travel = z_travel

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # Colour swatch + instruction
        header = QHBoxLayout()
        swatch = QLabel()
        swatch.setFixedSize(44, 44)
        swatch.setStyleSheet(
            f"background-color: {hex_color}; border: 2px solid #888; border-radius: 6px;"
        )
        header.addWidget(swatch)

        msg_label = QLabel(message)
        msg_label.setWordWrap(True)
        msg_label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        header.addWidget(msg_label, 1)
        layout.addLayout(header)

        # Live Z_DRAW adjustment controls
        z_row = QHBoxLayout()
        z_row.addWidget(QLabel("Z_DRAW (mm):"))
        self.z_spin = QDoubleSpinBox()
        self.z_spin.setRange(-2.0, 20.0)
        self.z_spin.setSingleStep(0.1)
        self.z_spin.setDecimals(2)
        self.z_spin.setValue(current_z_draw)
        z_row.addWidget(self.z_spin)

        btn_test = QPushButton("Test Z_DRAW")
        btn_test.clicked.connect(self._handle_test_draw)
        z_row.addWidget(btn_test)

        btn_lift = QPushButton("Lift Pen")
        btn_lift.clicked.connect(self._handle_lift)
        z_row.addWidget(btn_lift)
        layout.addLayout(z_row)

        # Continue / Cancel buttons
        btn_row = QHBoxLayout()
        btn_cancel = QPushButton("Cancel Plot")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_row.addStretch(1)

        btn_continue = QPushButton("Continue Plotting")
        btn_continue.setDefault(True)
        btn_continue.setStyleSheet(
            "background-color: #1F7A4C; color: white; font-weight: bold; padding: 6px 14px;"
        )
        btn_continue.clicked.connect(self.accept)
        btn_row.addWidget(btn_continue)
        layout.addLayout(btn_row)

    def _handle_test_draw(self) -> None:
        if self._on_test_z:
            self._on_test_z(self.z_spin.value())

    def _handle_lift(self) -> None:
        if self._on_test_z:
            self._on_test_z(self._z_travel)

    def selected_z_draw(self) -> float:
        return self.z_spin.value()
