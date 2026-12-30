"""Non-intrusive dialog for viewing, downloading, and installing app updates."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from src.core.paths import project_root
from src.core.updater import (
    ReleaseInfo,
    build_swap_script,
    can_git_fast_forward,
    detect_install_mode,
    get_install_target,
    is_dir_writable,
    run_git_pull_ff_only,
    select_release_asset,
    spawn_detached_command,
)
from src.core.version import APP_VERSION
from src.ui.update_worker import UpdateDownloadWorker


class UpdateDialog(QDialog):
    """Show release notes and handle frozen swap, git pull, or browser fallback."""

    restart_requested = Signal()
    skip_version_requested = Signal(str)

    def __init__(
        self,
        release_info: ReleaseInfo,
        is_plotting: bool = False,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._release = release_info
        self._is_plotting = is_plotting
        self._worker: UpdateDownloadWorker | None = None
        self._mode = detect_install_mode()
        self._asset = select_release_asset(release_info.assets)
        self._target = get_install_target()

        self.setWindowTitle(f"PlotterSlicer Update Available (v{release_info.version})")
        self.setMinimumWidth(480)
        self._build_ui()
        self._configure_actions()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        header = QLabel(
            f"<b>PlotterSlicer v{self._release.version}</b> is available "
            f"(you are running v{APP_VERSION})."
        )
        layout.addWidget(header)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setMaximumHeight(200)
        notes.setPlainText(self._release.body or "No release notes provided.")
        layout.addWidget(notes)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        btn_row = QHBoxLayout()
        self._btn_install = QPushButton("Download & Install")
        self._btn_git_pull = QPushButton("Update via Git")
        self._btn_browser = QPushButton("Open Release Page")
        self._btn_skip = QPushButton("Skip This Version")
        self._btn_close = QPushButton("Later")

        self._btn_install.clicked.connect(self._on_download_install)
        self._btn_git_pull.clicked.connect(self._on_git_pull)
        self._btn_browser.clicked.connect(self._on_open_browser)
        self._btn_skip.clicked.connect(self._on_skip_version)
        self._btn_close.clicked.connect(self.reject)

        for btn in (
            self._btn_install,
            self._btn_git_pull,
            self._btn_browser,
            self._btn_skip,
            self._btn_close,
        ):
            btn_row.addWidget(btn)
        layout.addLayout(btn_row)

    def _configure_actions(self) -> None:
        self._btn_install.setVisible(False)
        self._btn_git_pull.setVisible(False)

        if self._is_plotting:
            self._status_label.setText(
                "A plot is currently running. Finish or stop the plot before "
                "restarting or pulling updates."
            )
            return

        if self._mode == "frozen":
            self._configure_frozen_mode()
            return
        if self._mode == "git":
            self._configure_git_mode()
            return
        self._status_label.setText(
            "Running from a source archive. Open the release page to download "
            "the latest version."
        )

    def _configure_frozen_mode(self) -> None:
        if self._asset is None:
            self._status_label.setText(
                "No matching package was found for this OS/architecture. "
                "Open the release page to download manually."
            )
            return
        if not is_dir_writable(self._target):
            self._status_label.setText(
                f"Install folder is not writable ({self._target}). "
                "Open the release page to update manually."
            )
            return
        name = str(self._asset.get("name", ""))
        self._status_label.setText(f"Ready to download and install {name}.")
        self._btn_install.setVisible(True)

    def _configure_git_mode(self) -> None:
        can_ff, reason = can_git_fast_forward(project_root())
        if can_ff:
            self._status_label.setText(
                "Git checkout is clean. You can pull the latest commit directly."
            )
            self._btn_git_pull.setVisible(True)
            return
        self._status_label.setText(
            f"Git auto-pull unavailable: {reason} Open the release page or pull manually."
        )

    def _on_download_install(self) -> None:
        if self._asset is None or self._worker is not None:
            return
        self._btn_install.setEnabled(False)
        self._btn_skip.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._status_label.setText("Downloading update...")

        self._worker = UpdateDownloadWorker(self._asset, parent=self)
        self._worker.progress_changed.connect(self._on_progress)
        self._worker.download_ready.connect(self._on_download_ready)
        self._worker.download_failed.connect(self._on_download_failed)
        self._worker.start()

    def _on_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            self._progress.setRange(0, 100)
            pct = int(min(100, (downloaded * 100) / total))
            self._progress.setValue(pct)
        else:
            self._progress.setRange(0, 0)

    def _on_download_ready(self, extracted_root_str: str) -> None:
        self._worker = None
        extracted_root = Path(extracted_root_str)
        launch_exe = Path(sys.executable).resolve()
        try:
            _, argv = build_swap_script(
                extracted_root=extracted_root,
                target_path=self._target,
                pid=os.getpid(),
                launch_exe=launch_exe,
            )
            spawn_detached_command(argv)
        except Exception as exc:
            self._on_download_failed(f"Failed to launch updater: {exc}")
            return
        self._status_label.setText("Update ready. Restarting PlotterSlicer...")
        self.restart_requested.emit()
        self.accept()

    def _on_download_failed(self, error_msg: str) -> None:
        self._worker = None
        self._progress.setVisible(False)
        self._btn_install.setEnabled(True)
        self._btn_skip.setEnabled(True)
        self._status_label.setText(f"Update failed: {error_msg}")

    def _on_git_pull(self) -> None:
        self._btn_git_pull.setEnabled(False)
        ok, output = run_git_pull_ff_only(project_root())
        if ok:
            self._status_label.setText(
                f"Git pull succeeded. Restart PlotterSlicer to use v{self._release.version}.\n"
                f"{output}"
            )
            return
        self._btn_git_pull.setEnabled(True)
        self._status_label.setText(f"Git pull failed: {output}")

    def _on_open_browser(self) -> None:
        if self._release.html_url:
            QDesktopServices.openUrl(QUrl(self._release.html_url))

    def _on_skip_version(self) -> None:
        self.skip_version_requested.emit(self._release.version)
        self.reject()

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(2000)
        super().reject()
