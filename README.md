# PlotterSlicer

Open-source 2D pen plotter slicer desktop application inspired by OrcaSlicer, built for 2D plotters and converted 3D printers (such as the Monoprice Maker Select Plus / Wanhao Duplicator i3 Plus).

Licensed under the **GNU General Public License v3.0** (`LICENSE`). See `THIRD_PARTY_LICENSES.md` for dependency licenses.

## Features
- **OrcaSlicer-Style Multi-Object Plate (`PySide6`):** Prepare -> Slice workflow, interactive drag/scale bed canvas with optional OpenGL GPU viewport, Global/Objects sidebar tabs, Undo/Redo stack (`Ctrl+Z` / `Ctrl+Y`), and built-in Calibration tests.
- **Multi-Format Input & Editors:** Load `.svg`, `.png`, or `.jpg` files; clean up images in the built-in MS Paint-style Image Editor; edit paths directly in the Vector Editor; export clean Preview PNGs or Traced SVGs (with optional white paper background).
- **Stackable AI & Classic Vectorization:** Combine Neural Ink (`Informative Drawings` ONNX), U2-Net-P Background Removal, OpenCV Ink, Brightness Cutoff, Cel-Shaded Colour Regions, Colour-by-Number, and Photo Engraving (cumulative cross-hatch) with named Tracing Presets.
- **Modular Shading Engine:** Continuous Squiggle, Serpentine Hatch, Standard Hatch, Cross-Hatch, and Concentric / Luminance-matched shading with per-layer overrides and inset clipping (`shapely`).
- **Multi-Colour Pen-Swap & Direct Streaming:** Automatic colour grouping, Auto Black & White single-pen mode, draw time estimation, cross-platform USB-serial auto-detection (`pyserial`), background `QThread` streamer (Marlin / GRBL / RepRap dialects), Pause/Resume, Cancel, Emergency Stop (`M112`), and `.gcode` export.

## Quick Install (Download & Run)
Pre-built standalone binaries for **Linux**, **Windows**, and **macOS** are published on the GitHub Releases page (no Python setup required):

1. Download the archive for your OS from **Releases**:
   - **Linux:** `PlotterSlicer-linux-x86_64.tar.gz`
   - **Windows:** `PlotterSlicer-windows-amd64.zip`
   - **macOS:** `PlotterSlicer-macos-arm64.zip` (or `x86_64`)
2. Extract the archive and launch `PlotterSlicer` (`PlotterSlicer.exe` on Windows, `PlotterSlicer.app` on macOS).
3. *(Optional)* Install `potrace` on your system PATH for Inkscape-grade smooth Bezier tracing (PlotterSlicer automatically falls back to pure-Python OpenCV line-art tracing if `potrace` is not installed).
4. ONNX models (`Informative Drawings` and `U2-Net-P`) download automatically once on first use into your per-user app data directory, and `user_config.json` is saved there automatically.

## Run or Compile From Source
Requires **Python 3.10+** (tested on Python 3.12).

### 1. Clone and Install Dependencies
```bash
git clone https://github.com/AlexeyIvanovAI/PlotterSlicer.git
cd PlotterSlicer
python3 -m venv .venv
```
Activate the virtual environment:
- **Linux / macOS:** `source .venv/bin/activate`
- **Windows (PowerShell):** `.venv\Scripts\Activate.ps1`

Install Python packages:
```bash
pip install -r requirements.txt
```
*(Optional)* Install `potrace` for smooth Bezier line-art tracing:
- **Ubuntu / Debian:** `sudo apt install potrace`
- **macOS (Homebrew):** `brew install potrace`
- **Windows:** Download `potrace.exe` and place it on your `PATH` or in `PlotterSlicer/bin/potrace.exe`.

### 2. Run From Source
```bash
python main.py
```
You can also pass an SVG or image path directly:
```bash
python main.py /path/to/drawing.svg
```

### 3. Build a Standalone Binary Locally
```bash
pip install pyinstaller
python scripts/build.py --clean --archive
```
The compiled app is written to `dist/PlotterSlicer/` (or `dist/PlotterSlicer.app` on macOS), and the packaged release archive is written to `dist/PlotterSlicer-<os>-<arch>.tar.gz` (or `.zip`).

## Folder Structure
- `main.py` - Application entry point
- `assets/icons/` - Cross-platform app icons (`.png`, `.ico`, `.icns`)
- `scripts/build.py` & `PlotterSlicer.spec` - Cross-platform PyInstaller standalone build tooling
- `src/core/` - Paths (`paths.py`), config store, settings/presets, plate/history, G-code generator, optimizer, and time estimator
- `src/slicer/` - SVG parser, modular shading pattern registry (`patterns/`), G-code dialects, calibration tests, and slicing pipeline
- `src/vision/` - ONNX neural ink & background removal, Potrace wrapper, cel-colour & colour-by-number, photo engraving, and exporters
- `src/hardware/` - Cross-platform USB-serial port detector (`port_detector.py`) and threaded G-code streamer (`streamer.py`)
- `src/ui/` - Qt6 main window, 2D bed canvas, settings sidebar, printer dock, calibration dialog, image editor, and vector editor
