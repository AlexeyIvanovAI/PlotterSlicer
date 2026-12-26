# PlotterSlicer

`PlotterSlicer` is an open-source (GNU GPLv3) all-in-one 2D pen plotter slicer built for converted 3D printers (such as the Monoprice Maker Select Plus running ADVi3++), with modular G-code dialect support for GRBL/servo plotters. Instead of chaining four separate tools together -- a raster vectorizer, Inkscape, a path optimizer, and a serial sender -- `PlotterSlicer` handles image cleanup, vectorization, shading, toolpath sorting, and live USB streaming in one desktop application.

## Visual Pipeline Showcase

| 1. Photo to Sliced Vectors | 2. Live Plotting on a 3D Printer | 3. Final Physical Output |
| :---: | :---: | :---: |
| ![Photo to Sliced Vectors](docs/images/JpegToSvgConversionExample.jpg) | ![Live Plotting on a 3D Printer](docs/images/MidPlottingExample.jpg) | ![Final Physical Output](docs/images/DrawnByPlotterEndProduct.jpg) |

*Example hardware: Monoprice Maker Select Plus running ADVi3++ firmware with a Pentel R.S.V.P. ballpoint pen mounted to the print head.*

## What You Need (Prerequisites)

- **Hardware:**
  - A 3D printer with a pen mount (Marlin / ADVi3++ Z-axis pen lift) or a GRBL servo pen plotter.
  - A USB cable for direct plotting (or an SD card for offline `.gcode` files).
  - Paper taped or clipped flat to the bed.
- **Software:**
  - Standalone builds for Linux, Windows, and macOS require no extra Python or library installs.
  - Optional: NVIDIA CUDA drivers for faster ONNX neural tracing (falls back to CPU automatically if unavailable).
  - Optional: `potrace` on your `PATH` for Inkscape-style smooth Bezier outlines (falls back to built-in OpenCV line-art tracing if `potrace` is not installed).

## Core Features

- **ONNX Neural Ink & Background Removal:** CPU/CUDA-capable `Informative Drawings` line-art extraction and `U2-Net-P` (`u2netp.onnx`) subject isolation, downloaded once on first use.
- **Photo Engraving & Cel Colouring:** Cumulative multi-angle cross-hatching for real photographs, CIELAB k-means colour segmentation, and Colour-by-Number region labelling.
- **Named Vectorizer Presets:** Save, load, and delete custom checkbox/slider recipes (including a tuned `Photo Portrait` preset) in `user_config.json`.
- **Modular Shading Patterns (`PatternRegistry`):** Continuous Squiggle, Serpentine Hatch, Standard Hatch, Cross-Hatch, and Solid Fill with configurable inset clipping (`shapely`) and luminance-matched density.
- **Swappable G-Code Dialects (`DialectRegistry`):** Built-in `Marlin (Z-Axis)`, `GRBL (Servo M3/M5)`, and `Custom Template` profiles.
- **Direct USB Serial Streaming:** Cross-platform port auto-detection (`pyserial`), background `QThread` streamer with `ok` handshake, Pause/Resume, Cancel, Emergency Stop (`M112`), and interactive pen-swap pauses.
- **Fast Interactive Bed Canvas:** Multi-object 2D plate with drag/scale handles, optional OpenGL GPU viewport, built-in Image Editor and Vector Editor, and a bounded Undo/Redo stack (`Ctrl+Z` / `Ctrl+Y`).
- **Pre-Built Calibration Suite:** 5-point bed levelling grid, pen-height (`Z_DRAW`) step test, and hatch-density test pattern.

## Installation & Building From Source

### Option A: Download & Run (Recommended)
Pre-built standalone binaries for **Linux**, **Windows**, and **macOS** are published on the [Latest Releases](https://github.com/AlexeyIvanovAI/PlotterSlicer/releases/latest) page:

1. Download the archive for your OS:
   - **Linux:** `PlotterSlicer-linux-x86_64.tar.gz`
   - **Windows:** `PlotterSlicer-windows-amd64.zip`
   - **macOS:** `PlotterSlicer-macos-arm64.zip` (or `x86_64`)
2. Extract the archive and launch `PlotterSlicer` (`PlotterSlicer.exe` on Windows, `PlotterSlicer.app` on macOS).
3. *(Optional)* Install `potrace` on your system `PATH` for smooth Bezier line-art tracing.
4. ONNX models and `user_config.json` are stored automatically in your per-user application data directory.

### Option B: Run or Compile From Source
Requires **Python 3.10+** (tested on Python 3.12).

```bash
git clone https://github.com/AlexeyIvanovAI/PlotterSlicer.git
cd PlotterSlicer
python3 -m venv .venv
```

Activate the virtual environment:
- **Linux / macOS:** `source .venv/bin/activate`
- **Windows (PowerShell):** `.venv\Scripts\Activate.ps1`

Install dependencies and launch:
```bash
pip install -r requirements.txt
python main.py
```

You can also pass an SVG or image path directly:
```bash
python main.py /path/to/drawing.svg
```

To compile a standalone binary locally using PyInstaller:
```bash
pip install pyinstaller
python scripts/build.py --clean --archive
```
Build outputs are written to `dist/PlotterSlicer/` (or `dist/PlotterSlicer.app` on macOS) and packaged into `dist/PlotterSlicer-<os>-<arch>.tar.gz` or `.zip`.

## Quick-Start Workflow (First Plot in 5 Steps)

1. **Load an Image or SVG:** Click `Open SVG / Image` (or pass a file path on launch) to place your artwork on the 200x200 mm bed.
2. **Pick a Tracing Preset & Re-Trace:** In the `Objects` tab, choose a preset (such as `Photo Portrait` or `Anime Line Art + Colour`), toggle any stackable trace passes you want, and click `Re-Trace Image`.
3. **Set Bed Size & Pen Heights:** In the `Global` tab, verify your bed dimensions, printable area, `Z_DRAW` (pen down height, default `1.4 mm`), and `Z_TRAVEL` (pen lift height, default `10.0 mm`).
4. **Hit `Slice`:** Inspect the toolpaths, layer colours, and estimated plot time on the 2D preview canvas.
5. **Click `Start Plot` (or `Export G-Code`):** Select your USB serial port and stream directly to the printer, or save a `.gcode` file to an SD card.

## Project Architecture & License

```text
PlotterSlicer/
|-- main.py                  # Application entry point and window/icon setup
|-- PlotterSlicer.spec       # Cross-platform PyInstaller bundle configuration
|-- scripts/build.py         # Standalone build and archive packager
|-- docs/images/             # Showcase photos for README
|-- assets/icons/            # App icons (.png, .ico, .icns)
|-- src/
|   |-- core/                # Settings, presets, config store, plate/history, G-code, optimizer, time estimator
|   |-- vision/              # ONNX neural ink & bg removal, Potrace, cel colour, photo engraving, exporters
|   |-- slicer/              # SVG parser, PatternRegistry shading, DialectRegistry, calibration, pipeline
|   |-- hardware/            # Serial port auto-detection and threaded G-code streamer
|   |-- ui/                  # Qt6 main window, 2D bed canvas, settings sidebar, printer dock, editors
|-- tests/                   # Unit tests for presets, exports, history, dialects, patterns, portability
```

Licensed under the **GNU General Public License v3.0** (`LICENSE`). See `THIRD_PARTY_LICENSES.md` for dependency licenses.
