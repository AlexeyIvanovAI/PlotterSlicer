# @author Alexey Ivanov
"""Printer connection and live G-code streaming control panel."""

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.time_estimator import format_duration, format_mmss
from src.hardware.port_detector import default_port_placeholder, detect_serial_ports


class PrinterPanel(QWidget):
    """Right-hand panel for serial port selection, streaming controls, and status log."""

    start_requested              = Signal(str, int)        # port, baud_rate
    sd_print_requested           = Signal(str, int)        # port, baud_rate
    refresh_sd_files_requested   = Signal(str, int)        # port, baud_rate
    print_existing_sd_requested  = Signal(str, int, str)   # port, baud_rate, filename
    resume_interrupted_requested = Signal(str, int, bool)  # port, baud_rate, confirm_z
    pause_requested              = Signal()
    resume_requested             = Signal()
    cancel_requested             = Signal()
    estop_requested              = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(260)
        self.setMaximumWidth(320)
        self._is_paused = False

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Connection group
        conn_box = QGroupBox("Printer Connection")
        conn_layout = QVBoxLayout(conn_box)

        port_row = QHBoxLayout()
        self.port_combo = QComboBox()
        self.port_combo.setEditable(True)
        btn_refresh = QPushButton("Refresh")
        btn_refresh.setFixedWidth(70)
        btn_refresh.clicked.connect(self.refresh_ports)
        port_row.addWidget(self.port_combo, 1)
        port_row.addWidget(btn_refresh)
        conn_layout.addWidget(QLabel("Serial Port:"))
        conn_layout.addLayout(port_row)

        baud_row = QHBoxLayout()
        baud_row.addWidget(QLabel("Baud Rate:"))
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(["115200", "250000", "57600", "9600"])
        self.baud_combo.setCurrentText("115200")
        baud_row.addWidget(self.baud_combo, 1)
        conn_layout.addLayout(baud_row)
        root.addWidget(conn_box)

        # Stream controls group
        ctrl_box = QGroupBox("Plot Execution")
        ctrl_layout = QVBoxLayout(ctrl_box)

        self.btn_start = QPushButton("Start Plot (USB)")
        self.btn_start.setStyleSheet(
            "background-color: #1F7A4C; color: white; font-weight: bold; padding: 8px;"
        )
        self.btn_start.clicked.connect(self._on_start)
        ctrl_layout.addWidget(self.btn_start)

        # TODO: SD card workflow disabled for now
        # self.btn_sd_print = QPushButton("Upload to SD & Print")
        # self.btn_sd_print.setStyleSheet(
        #     "background-color: #1D4ED8; color: white; font-weight: bold; padding: 7px;"
        # )
        # self.btn_sd_print.clicked.connect(self._on_sd_print)
        # ctrl_layout.addWidget(self.btn_sd_print)
        #
        # sd_pick_row = QHBoxLayout()
        # self.sd_file_combo = QComboBox()
        # self.sd_file_combo.setPlaceholderText("SD card files...")
        # self.btn_refresh_sd = QPushButton("Refresh SD")
        # self.btn_refresh_sd.setFixedWidth(84)
        # self.btn_refresh_sd.clicked.connect(self._on_refresh_sd)
        # sd_pick_row.addWidget(self.sd_file_combo, 1)
        # sd_pick_row.addWidget(self.btn_refresh_sd)
        # ctrl_layout.addLayout(sd_pick_row)
        #
        # self.btn_print_sd_existing = QPushButton("Print Selected SD File")
        # self.btn_print_sd_existing.setEnabled(False)
        # self.btn_print_sd_existing.clicked.connect(self._on_print_existing_sd)
        # ctrl_layout.addWidget(self.btn_print_sd_existing)

        self.btn_resume_job = QPushButton("Resume Interrupted Plot")
        self.btn_resume_job.setStyleSheet(
            "background-color: #B45309; color: white; font-weight: bold; padding: 6px;"
        )
        self.btn_resume_job.setVisible(False)
        self.btn_resume_job.clicked.connect(self._on_resume_interrupted)
        ctrl_layout.addWidget(self.btn_resume_job)

        self.chk_confirm_z = QCheckBox("Re-confirm Z height on resume")
        self.chk_confirm_z.setVisible(False)
        ctrl_layout.addWidget(self.chk_confirm_z)

        mid_row = QHBoxLayout()
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._on_pause_resume)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)
        mid_row.addWidget(self.btn_pause)
        mid_row.addWidget(self.btn_cancel)
        ctrl_layout.addLayout(mid_row)

        self.btn_estop = QPushButton("EMERGENCY STOP (M112)")
        self.btn_estop.setStyleSheet(
            "background-color: #B82525; color: white; font-weight: bold; padding: 8px;"
        )
        self.btn_estop.setEnabled(False)
        self.btn_estop.clicked.connect(self.estop_requested.emit)
        ctrl_layout.addWidget(self.btn_estop)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        ctrl_layout.addWidget(self.progress)

        self.status_label = QLabel("Status: Idle")
        ctrl_layout.addWidget(self.status_label)

        self.est_label   = QLabel("Est. Time: --")
        self.timer_label = QLabel("Elapsed: 00:00  |  Remaining: --:--")
        ctrl_layout.addWidget(self.est_label)
        ctrl_layout.addWidget(self.timer_label)
        root.addWidget(ctrl_box)

        # Log output
        log_box    = QGroupBox("Printer Log")
        log_layout = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(400)
        log_layout.addWidget(self.log_view)
        root.addWidget(log_box, 1)

        self._est_total_sec = 0.0
        self._elapsed_sec   = 0
        self._progress_frac = 0.0
        self._active_state  = "idle"
        self._clock         = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._on_tick)

        self.refresh_ports()

    def set_estimated_time(self, total_sec: float) -> None:
        self._est_total_sec = max(0.0, float(total_sec))
        self.est_label.setText(f"Est. Time: {format_duration(self._est_total_sec)}")

    def refresh_ports(self) -> None:
        if self._active_state in ("running", "paused"):
            return
        current = self.selected_port()
        self.port_combo.clear()
        ports = detect_serial_ports()
        if not ports:
            fallback = default_port_placeholder()
            self.port_combo.addItem(fallback, fallback)
        else:
            for info in ports:
                self.port_combo.addItem(info.display_label(), info.device)
            for i in range(self.port_combo.count()):
                if self.port_combo.itemData(i) == current:
                    self.port_combo.setCurrentIndex(i)
                    break

    def selected_port(self) -> str:
        idx = self.port_combo.currentIndex()
        if idx >= 0 and self.port_combo.itemText(idx) == self.port_combo.currentText():
            data = self.port_combo.itemData(idx)
            if data: return str(data)
        return self.port_combo.currentText().split(" - ", 1)[0].strip()

    def selected_baud(self) -> int:
        return int(self.baud_combo.currentText())

    def append_log(self, msg: str) -> None:
        self.log_view.appendPlainText(msg)

    def set_progress(self, current: int, total: int) -> None:
        if total <= 0:
            self.progress.setValue(0)
            self._progress_frac = 0.0
            return
        self._progress_frac = min(1.0, max(0.0, current / float(total)))
        pct = int(round(100.0 * self._progress_frac))
        self.progress.setValue(pct)
        self.status_label.setText(f"Streaming: {current} / {total} ({pct}%)")
        self._refresh_timer_label()

    def set_state(self, state: str) -> None:
        running = state in ("running", "paused")
        self._is_paused    = state == "paused"
        self._active_state = state

        self.btn_start.setEnabled(not running)
        # TODO: SD card workflow disabled for now
        # self.btn_sd_print.setEnabled(not running)
        # self.sd_file_combo.setEnabled(not running)
        # self.btn_refresh_sd.setEnabled(not running)
        # self.btn_print_sd_existing.setEnabled((not running) and self.sd_file_combo.count() > 0)
        self.btn_pause.setEnabled(running)
        self.btn_pause.setText("Resume" if self._is_paused else "Pause")
        self.btn_cancel.setEnabled(running)
        self.btn_estop.setEnabled(running)
        self.port_combo.setEnabled(not running)
        self.baud_combo.setEnabled(not running)
        self.status_label.setText(f"Status: {state.capitalize()}")

        if running and not self._clock.isActive():
            self._clock.start()
        elif not running and self._clock.isActive():
            self._clock.stop()

        if state == "finished":
            actual_str = format_duration(self._elapsed_sec)
            est_str    = format_duration(self._est_total_sec)
            self.append_log(f"Plot finished in {actual_str} (Est. {est_str}).")
            self.timer_label.setText(f"Actual: {actual_str}  (Est. {est_str})")

    # TODO: SD card workflow disabled for now
    # def set_sd_files(self, files: list) -> None:
    #     current = self.sd_file_combo.currentText()
    #     self.sd_file_combo.clear()
    #     for name in files:
    #         self.sd_file_combo.addItem(name)
    #     if current and current in files:
    #         self.sd_file_combo.setCurrentText(current)
    #     running = self._active_state in ("running", "paused")
    #     self.btn_print_sd_existing.setEnabled((not running) and len(files) > 0)
    #     self.btn_refresh_sd.setEnabled(not running)

    def _on_tick(self) -> None:
        # Pause-aware: only advance elapsed seconds while actively streaming.
        if self._active_state == "running":
            self._elapsed_sec += 1
            self._refresh_timer_label()

    def _refresh_timer_label(self) -> None:
        elapsed_str = format_mmss(self._elapsed_sec)
        if self._progress_frac >= 0.05 and self._elapsed_sec > 2:
            rem_sec = self._elapsed_sec * (1.0 - self._progress_frac) / self._progress_frac
            rem_str = format_mmss(rem_sec)
        elif self._est_total_sec > 0:
            rem_str = format_mmss(max(0.0, self._est_total_sec - self._elapsed_sec))
        else:
            rem_str = "--:--"
        self.timer_label.setText(f"Elapsed: {elapsed_str}  |  Remaining: ~{rem_str}")

    def _reset_run_metrics(self) -> None:
        self._elapsed_sec   = 0
        self._progress_frac = 0.0
        self.progress.setValue(0)
        self._refresh_timer_label()

    def _on_start(self) -> None:
        port = self.selected_port()
        baud = self.selected_baud()
        if not port:
            self.append_log("No serial port selected.")
            return
        self._reset_run_metrics()
        self.start_requested.emit(port, baud)

    # TODO: SD card workflow disabled for now
    # def _on_sd_print(self) -> None:
    #     port = self.selected_port()
    #     baud = self.selected_baud()
    #     if not port:
    #         self.append_log("No serial port selected.")
    #         return
    #     self._reset_run_metrics()
    #     self.sd_print_requested.emit(port, baud)
    #
    # def _on_refresh_sd(self) -> None:
    #     port = self.selected_port()
    #     baud = self.selected_baud()
    #     if not port:
    #         self.append_log("No serial port selected.")
    #         return
    #     self.btn_refresh_sd.setEnabled(False)
    #     self.refresh_sd_files_requested.emit(port, baud)
    #
    # def _on_print_existing_sd(self) -> None:
    #     port = self.selected_port()
    #     baud = self.selected_baud()
    #     filename = self.sd_file_combo.currentText().strip()
    #     if not port or not filename:
    #         self.append_log("Select a serial port and an SD file first.")
    #         return
    #     self._reset_run_metrics()
    #     self.print_existing_sd_requested.emit(port, baud, filename)

    def set_resumable_checkpoint(self, checkpoint) -> None:
        has_cp = checkpoint is not None
        self.btn_resume_job.setVisible(has_cp)
        self.chk_confirm_z.setVisible(has_cp)
        if has_cp:
            self.btn_resume_job.setText(f"Resume Plot ({checkpoint.percent_complete:.1f}%)")

    def _on_resume_interrupted(self) -> None:
        port = self.selected_port()
        baud = self.selected_baud()
        if not port:
            self.append_log("No serial port selected.")
            return
        self.resume_interrupted_requested.emit(port, baud, self.chk_confirm_z.isChecked())

    def _on_pause_resume(self) -> None:
        if self._is_paused:
            self.resume_requested.emit()
        else:
            self.pause_requested.emit()
