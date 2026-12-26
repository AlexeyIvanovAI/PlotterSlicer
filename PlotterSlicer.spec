# @author Alexey Ivanov
# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for PlotterSlicer (Linux, Windows, macOS)."""

from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve()

ICON_MAP = {
    "win32":  ROOT / "assets" / "icons" / "plotterslicer.ico",
    "darwin": ROOT / "assets" / "icons" / "plotterslicer.icns",
}
ICON_FILE = ICON_MAP.get(sys.platform, ROOT / "assets" / "icons" / "plotterslicer.png")

DATAS = [
    (str(ROOT / "assets" / "icons"), "assets/icons"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
]

BINARIES = []
BINARIES += collect_dynamic_libs("onnxruntime")
BINARIES += collect_dynamic_libs("shapely")

POTRACE_NAME = "potrace.exe" if sys.platform == "win32" else "potrace"
BUNDLED_POTRACE = ROOT / "bin" / POTRACE_NAME
if BUNDLED_POTRACE.is_file():
    BINARIES.append((str(BUNDLED_POTRACE), "bin"))

HIDDEN_IMPORTS = [
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtOpenGL",
    "serial.tools.list_ports",
    "svgelements",
    "shapely",
    "onnxruntime",
]
HIDDEN_IMPORTS += collect_submodules("src")

EXCLUDES = [
    "tkinter",
    "matplotlib",
    "pytest",
    "unittest",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=BINARIES,
    datas=DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PlotterSlicer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON_FILE) if ICON_FILE.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PlotterSlicer",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="PlotterSlicer.app",
        icon=str(ICON_FILE) if ICON_FILE.is_file() else None,
        bundle_identifier="com.plotterslicer.app",
    )
