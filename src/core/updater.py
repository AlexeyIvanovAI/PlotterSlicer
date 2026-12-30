"""Self-contained application updater for PlotterSlicer (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.core.paths import is_frozen, project_root
from src.core.version import GITHUB_REPO

_ALLOWED_API_HOSTS = ("api.github.com",)
_ALLOWED_DOWNLOAD_SUFFIXES = (
    "github.com",
    ".githubusercontent.com",
)
_CHUNK_SIZE = 65536


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata for a GitHub release."""

    tag_name: str
    version: str
    html_url: str
    body: str = ""
    assets: list[dict[str, Any]] = field(default_factory=list)


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.2.0' into an integer tuple."""
    cleaned = version_str.strip().lstrip("vV")
    if not cleaned:
        return (0,)
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts: list[int] = []
    for token in core.split("."):
        digits = ""
        for ch in token:
            if not ch.isdigit():
                break
            digits += ch
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if latest is strictly newer than current."""
    a = list(parse_version(latest))
    b = list(parse_version(current))
    max_len = max(len(a), len(b))
    a.extend([0] * (max_len - len(a)))
    b.extend([0] * (max_len - len(b)))
    return tuple(a) > tuple(b)


def _normalize_arch(machine: str) -> str:
    """Normalize CPU architecture names to match release artifact naming."""
    m = machine.strip().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    return m


def _expected_asset_patterns(system: str, arch: str) -> tuple[str, ...]:
    """Return ordered substring patterns for the current OS and architecture."""
    if system == "darwin":
        return (f"macos-{arch}.zip",)
    if system == "windows":
        win_arch = "amd64" if arch == "x86_64" else arch
        return (f"windows-{win_arch}.zip", "windows-amd64.zip")
    if system == "linux":
        return (f"linux-{arch}.tar.gz",)
    return ()


def select_release_asset(
    assets: list[dict[str, Any]],
    system: str | None = None,
    machine: str | None = None,
) -> dict[str, Any] | None:
    """Pick the matching platform archive asset from a release asset list."""
    sys_name = (system or platform.system()).strip().lower()
    arch = _normalize_arch(machine or platform.machine())
    patterns = _expected_asset_patterns(sys_name, arch)
    for pattern in patterns:
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if pattern in name:
                return asset
    return None


def _validate_github_url(url: str, api_only: bool = False) -> None:
    """Ensure URL uses HTTPS and points to a trusted GitHub domain."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
    host = (parsed.hostname or "").lower()
    if api_only:
        if host not in _ALLOWED_API_HOSTS:
            raise ValueError(f"Untrusted API host: {host}")
        return
    if any(host == s or host.endswith(s) for s in _ALLOWED_DOWNLOAD_SUFFIXES):
        return
    raise ValueError(f"Untrusted download host: {host}")


def fetch_latest_release(
    repo: str = GITHUB_REPO,
    timeout: float = 10.0,
) -> ReleaseInfo:
    """Fetch latest release metadata from the GitHub Releases API."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    _validate_github_url(url, api_only=True)
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "PlotterSlicer-Updater",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if getattr(resp, "status", 200) != 200:
            raise RuntimeError(f"GitHub API returned HTTP {resp.status}")
        payload = json.loads(resp.read().decode("utf-8"))
    tag = str(payload.get("tag_name", "")).strip()
    if not tag:
        raise ValueError("Release payload missing tag_name")
    return ReleaseInfo(
        tag_name=tag,
        version=tag.lstrip("vV"),
        html_url=str(payload.get("html_url", "")),
        body=str(payload.get("body", "") or ""),
        assets=list(payload.get("assets", []) or []),
    )


def _normalize_sha256(digest: str) -> str:
    """Strip optional 'sha256:' prefix and lowercase hex digest."""
    cleaned = digest.strip().lower()
    if cleaned.startswith("sha256:"):
        return cleaned[len("sha256:") :]
    return cleaned


def download_asset(
    url: str,
    dest_path: Path,
    expected_sha256: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Stream a GitHub release asset to disk with optional SHA-256 verification."""
    _validate_github_url(url, api_only=False)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "PlotterSlicer-Updater"})
    hasher = hashlib.sha256()
    downloaded = 0

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                raise RuntimeError(f"Download failed with HTTP {resp.status}")
            total_hdr = resp.headers.get("Content-Length")
            total = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
            with open(part_path, "wb") as fh:
                downloaded = _stream_response(
                    resp, fh, hasher, total, progress_cb, cancel_check
                )
        if expected_sha256:
            expected = _normalize_sha256(expected_sha256)
            actual = hasher.hexdigest().lower()
            if actual != expected:
                raise ValueError(
                    f"SHA-256 mismatch: expected {expected}, got {actual}"
                )
        os.replace(part_path, dest_path)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise

    if progress_cb is not None:
        progress_cb(downloaded, downloaded)
    return dest_path


def _stream_response(
    resp: Any,
    fh: Any,
    hasher: Any,
    total: int,
    progress_cb: Callable[[int, int], None] | None,
    cancel_check: Callable[[], bool] | None,
) -> int:
    """Read HTTP response chunks to file and update hash/progress."""
    downloaded = 0
    while True:
        if cancel_check is not None and cancel_check():
            raise RuntimeError("Download cancelled")
        chunk = resp.read(_CHUNK_SIZE)
        if not chunk:
            break
        fh.write(chunk)
        hasher.update(chunk)
        downloaded += len(chunk)
        if progress_cb is not None:
            progress_cb(downloaded, total)
    return downloaded


def _validate_archive_member(name: str, dest_resolved: Path) -> Path:
    """Verify an archive member path stays strictly inside dest_resolved."""
    if not name or name.startswith("/") or name.startswith("\\"):
        raise ValueError(f"Unsafe absolute archive path: {name}")
    if len(name) >= 2 and name[1] == ":":
        raise ValueError(f"Unsafe drive-qualified archive path: {name}")
    parts = Path(name).parts
    if ".." in parts:
        raise ValueError(f"Path traversal detected in archive member: {name}")
    target = (dest_resolved / name).resolve()
    if not target.is_relative_to(dest_resolved):
        raise ValueError(f"Archive member escapes destination: {name}")
    return target


def _extract_zip_safe(archive_path: Path, dest_dir: Path) -> None:
    """Validate zip members and extract safely (using ditto on macOS)."""
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            _validate_archive_member(info.filename, dest_resolved)
            mode = (info.external_attr >> 16) & 0o170000
            if sys.platform != "darwin" and mode == stat.S_IFLNK:
                raise ValueError(f"Symlink blocked in zip archive: {info.filename}")
        if sys.platform == "darwin" and Path("/usr/bin/ditto").exists():
            subprocess.run(
                ["/usr/bin/ditto", "-x", "-k", str(archive_path), str(dest_dir)],
                check=True,
            )
            return
        zf.extractall(dest_dir)


def _extract_tar_safe(archive_path: Path, dest_dir: Path) -> None:
    """Validate tar members against traversal and symlinks before extracting."""
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        for member in members:
            if member.issym() or member.islnk():
                raise ValueError(f"Symlink/hardlink blocked in tar: {member.name}")
            _validate_archive_member(member.name, dest_resolved)
        tf.extractall(dest_dir, members=members)


def safe_extract_archive(archive_path: Path, dest_dir: Path) -> Path:
    """Safely extract a .zip or .tar.gz release archive and return root folder."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    lower = archive_path.name.lower()
    if lower.endswith(".zip"):
        _extract_zip_safe(archive_path, dest_dir)
    elif lower.endswith(".tar.gz") or lower.endswith(".tgz") or lower.endswith(".tar"):
        _extract_tar_safe(archive_path, dest_dir)
    else:
        raise ValueError(f"Unsupported archive format: {archive_path.name}")

    entries = [p for p in dest_dir.iterdir() if not p.name.startswith("__MACOSX")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest_dir


def detect_install_mode(app_root: Path | None = None) -> str:
    """Return 'frozen', 'git', or 'source' for the running installation."""
    if is_frozen():
        return "frozen"
    root = app_root or project_root()
    if (root / ".git").exists():
        return "git"
    return "source"


def get_install_target() -> Path:
    """Return the directory or .app bundle that should be replaced on update."""
    if not is_frozen():
        return project_root()
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        for parent in exe.parents:
            if parent.name.endswith(".app"):
                return parent
    return exe.parent


def is_dir_writable(path: Path) -> bool:
    """Return True if the current user can create/modify files inside path."""
    probe_dir = path if path.is_dir() else path.parent
    if not probe_dir.exists():
        return False
    probe = probe_dir / f".write_probe_{os.getpid()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _build_windows_swap_script(
    extracted_root: Path,
    target_path: Path,
    pid: int,
    launch_exe: Path | None,
    work_dir: Path,
) -> tuple[Path, list[str]]:
    """Create a detached .bat script to swap the Windows app directory."""
    script_path = work_dir / "apply_update.bat"
    backup_path = target_path.with_name(target_path.name + ".bak")
    lines = [
        "@echo off",
        "setlocal",
        f"set PID={pid}",
        ":wait_loop",
        'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL',
        "if not errorlevel 1 (",
        "  timeout /t 1 /nobreak >NUL",
        "  goto wait_loop",
        ")",
        f'if exist "{backup_path}" rmdir /S /Q "{backup_path}"',
        f'if exist "{target_path}" move "{target_path}" "{backup_path}"',
        f'move "{extracted_root}" "{target_path}"',
        "if errorlevel 1 (",
        f'  if exist "{backup_path}" move "{backup_path}" "{target_path}"',
        "  exit /b 1",
        ")",
        f'if exist "{backup_path}" rmdir /S /Q "{backup_path}"',
    ]
    if launch_exe is not None:
        lines.append(f'start "" "{launch_exe}"')
    lines.append('del "%~f0"')
    script_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script_path, ["cmd.exe", "/c", str(script_path)]


def _build_posix_swap_script(
    extracted_root: Path,
    target_path: Path,
    pid: int,
    launch_exe: Path | None,
    work_dir: Path,
    platform_name: str,
) -> tuple[Path, list[str]]:
    """Create a detached POSIX shell script to swap the app folder or .app."""
    script_path = work_dir / "apply_update.sh"
    backup_path = target_path.with_name(target_path.name + ".bak")
    launch_cmd = ""
    if platform_name == "darwin":
        launch_cmd = f'open "{target_path}"'
    elif launch_exe is not None:
        launch_cmd = f'"{launch_exe}" >/dev/null 2>&1 &'

    lines = [
        "#!/bin/sh",
        "set -e",
        "COUNT=0",
        f'while kill -0 {pid} 2>/dev/null && [ "$COUNT" -lt 60 ]; do',
        "  sleep 0.5",
        "  COUNT=$((COUNT + 1))",
        "done",
        f'rm -rf "{backup_path}"',
        f'if [ -e "{target_path}" ]; then',
        f'  mv "{target_path}" "{backup_path}"',
        "fi",
        f'if ! mv "{extracted_root}" "{target_path}"; then',
        f'  if [ -e "{backup_path}" ]; then mv "{backup_path}" "{target_path}"; fi',
        "  exit 1",
        "fi",
        f'rm -rf "{backup_path}"',
    ]
    if launch_cmd:
        lines.append(launch_cmd)
    lines.append(f'rm -f "{script_path}"')
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script_path, 0o755)
    return script_path, ["/bin/sh", str(script_path)]


def build_swap_script(
    extracted_root: Path,
    target_path: Path,
    pid: int,
    launch_exe: Path | None = None,
    work_dir: Path | None = None,
    platform_name: str | None = None,
) -> tuple[Path, list[str]]:
    """Generate a detached update-swap script and return (script_path, argv)."""
    plat = (platform_name or sys.platform).lower()
    staging = work_dir or Path(tempfile.mkdtemp(prefix="plotterslicer_swap_"))
    staging.mkdir(parents=True, exist_ok=True)
    if plat.startswith("win"):
        return _build_windows_swap_script(
            extracted_root, target_path, pid, launch_exe, staging
        )
    return _build_posix_swap_script(
        extracted_root, target_path, pid, launch_exe, staging, plat
    )


def spawn_detached_command(argv: list[str]) -> None:
    """Launch a background helper command detached from the current process."""
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform.startswith("win"):
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(argv, **kwargs)


def can_git_fast_forward(repo_dir: Path) -> tuple[bool, str]:
    """Check whether repo_dir is a clean git checkout on a named branch."""
    if not (repo_dir / ".git").exists():
        return False, "Not a git repository."
    status = subprocess.run(
        ["git", "-C", str(repo_dir), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode != 0:
        return False, status.stderr.strip() or "git status failed."
    if status.stdout.strip():
        return False, "Working tree has uncommitted changes."
    branch = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if branch.returncode != 0 or branch.stdout.strip() == "HEAD":
        return False, "Repository is in detached HEAD state."
    return True, "Ready to fast-forward."


def run_git_pull_ff_only(repo_dir: Path) -> tuple[bool, str]:
    """Run 'git pull --ff-only' in repo_dir and return (success, output)."""
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), "pull", "--ff-only"],
        capture_output=True,
        text=True,
        check=False,
    )
    combined = "\n".join(
        part.strip() for part in (proc.stdout, proc.stderr) if part.strip()
    )
    return proc.returncode == 0, combined or "git pull completed."
