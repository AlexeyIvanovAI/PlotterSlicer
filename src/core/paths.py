# @author Alexey Ivanov
"""Cross-platform resource, config, and model path resolution (source and PyInstaller bundles)."""

import os
from pathlib import Path
import sys


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller standalone bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def project_root() -> Path:
    """Return the bundle root (sys._MEIPASS) when frozen, else the repository root."""
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def resource_path(rel_path: str) -> Path:
    """Resolve a bundled read-only asset path (icons, binaries, etc.) cleanly across OSes."""
    return project_root() / rel_path


def get_user_data_dir() -> Path:
    """Return a writable per-user config/cache directory for frozen apps, or repo root from source."""
    if not is_frozen():
        return Path(__file__).resolve().parents[2]
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        return base / "PlotterSlicer"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PlotterSlicer"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "PlotterSlicer"


def get_user_config_path() -> Path:
    """Return writable path to user_config.json."""
    return get_user_data_dir() / "user_config.json"


def get_models_dir() -> Path:
    """Return writable directory for downloaded ONNX models."""
    return get_user_data_dir() / "models"
