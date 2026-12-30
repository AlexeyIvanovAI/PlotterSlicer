"""Background Qt workers for checking and downloading PlotterSlicer updates."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal

from src.core.updater import (
    download_asset,
    fetch_latest_release,
    is_newer_version,
    safe_extract_archive,
)
from src.core.version import APP_VERSION, GITHUB_REPO


class UpdateCheckWorker(QThread):
    """Fetch the latest GitHub release off the UI thread."""

    update_available = Signal(object)
    up_to_date = Signal(str)
    check_failed = Signal(str)

    def __init__(
        self,
        current_version: str = APP_VERSION,
        repo: str = GITHUB_REPO,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._current_version = current_version
        self._repo = repo

    def run(self) -> None:
        try:
            info = fetch_latest_release(repo=self._repo)
            if is_newer_version(info.version, self._current_version):
                self.update_available.emit(info)
            else:
                self.up_to_date.emit(self._current_version)
        except Exception as exc:
            self.check_failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    """Download and safely extract a release asset in the background."""

    progress_changed = Signal(int, int)
    download_ready = Signal(str)
    download_failed = Signal(str)

    def __init__(
        self,
        asset: dict[str, Any],
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._asset = dict(asset)
        self._cancelled = False

    def request_cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            url = str(self._asset.get("browser_download_url", ""))
            name = str(self._asset.get("name", "update.bin"))
            digest = self._asset.get("digest")
            expected_sha = str(digest) if digest else None

            staging = Path(tempfile.mkdtemp(prefix="plotterslicer_upd_"))
            archive_path = staging / name
            extract_dir = staging / "extracted"

            download_asset(
                url=url,
                dest_path=archive_path,
                expected_sha256=expected_sha,
                progress_cb=self.progress_changed.emit,
                cancel_check=lambda: self._cancelled,
            )
            extracted_root = safe_extract_archive(archive_path, extract_dir)
            archive_path.unlink(missing_ok=True)
            self.download_ready.emit(str(extracted_root))
        except Exception as exc:
            self.download_failed.emit(str(exc))
