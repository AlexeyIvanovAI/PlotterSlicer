# @author Alexey Ivanov
"""Cross-platform standalone build script for PlotterSlicer (Linux, Windows, macOS)."""

import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT     = Path(__file__).resolve().parents[1]
SPEC     = ROOT / "PlotterSlicer.spec"
DIST_DIR = ROOT / "dist"
APP_NAME = "PlotterSlicer"


def _platform_tag() -> str:
    if sys.platform.startswith("win"):
        os_name = "windows"
    elif sys.platform == "darwin":
        os_name = "macos"
    else:
        os_name = "linux"
    arch = platform.machine().lower() or "x86_64"
    return f"{os_name}-{arch}"


def _run_pyinstaller(clean: bool) -> None:
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm"]
    if clean:
        cmd.append("--clean")
    cmd.append(str(SPEC))
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def _package_archive() -> Path:
    tag = _platform_tag()
    if sys.platform == "darwin":
        src_dir = DIST_DIR / f"{APP_NAME}.app"
        if not src_dir.exists():
            raise FileNotFoundError(f"Expected build output at {src_dir}")
        archive = DIST_DIR / f"{APP_NAME}-{tag}.zip"
        if archive.exists():
            archive.unlink()
        # Preserve macOS .app symlinks and bundle metadata instead of dereferencing them
        subprocess.run(
            ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(src_dir), str(archive)],
            check=True,
        )
        print(f"Packaged archive: {archive}")
        return archive

    if sys.platform.startswith("win"):
        src_dir = DIST_DIR / APP_NAME
        fmt     = "zip"
    else:
        src_dir = DIST_DIR / APP_NAME
        fmt     = "gztar"

    if not src_dir.exists():
        raise FileNotFoundError(f"Expected build output at {src_dir}")

    base_name = DIST_DIR / f"{APP_NAME}-{tag}"
    archive   = Path(shutil.make_archive(str(base_name), fmt, root_dir=str(DIST_DIR), base_dir=src_dir.name))
    print(f"Packaged archive: {archive}")
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone PlotterSlicer bundle.")
    parser.add_argument("--clean", action="store_true", help="Clear PyInstaller cache before building.")
    parser.add_argument("--archive", action="store_true", help="Create a release .tar.gz or .zip archive.")
    args = parser.parse_args()

    _run_pyinstaller(clean=args.clean)
    if args.archive:
        _package_archive()
    print(f"Build complete: {DIST_DIR / APP_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
