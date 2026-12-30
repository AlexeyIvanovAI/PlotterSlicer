# PlotterSlicer

`PlotterSlicer` is an open-source (GNU GPLv3) 2D pen plotter slicer I built for converted 3D printers like my Monoprice Maker Select Plus, with modular G-code support if you are running a GRBL servo plotter instead. Normally, turning a photo or SVG into a pen plot means juggling four separate apps: a raster vectorizer, Inkscape, a path sorter, and Pronterface or OctoPrint. That workflow gets old fast, so `PlotterSlicer` puts the entire pipeline in one window. It takes an image or SVG, cleans it up, generates hatch or squiggle shading, sorts the toolpaths, and fires the Marlin G-code straight over USB.

## Visual Pipeline Showcase

| 1. Photo to Sliced Vectors | 2. Live Plotting on a 3D Printer | 3. Final Physical Output |
| :---: | :---: | :---: |
| ![Photo to Sliced Vectors](docs/images/JpegToSvgConversionExample.jpg) | ![Live Plotting on a 3D Printer](docs/images/MidPlottingExample.jpg) | ![Final Physical Output](docs/images/DrawnByPlotterEndProduct.jpg) |

*Shown above: a Monoprice Maker Select Plus running ADVi3++ firmware with a Pentel R.S.V.P. ballpoint pen mounted to the print head.*

## What You Need

- **On the hardware side of things:**
  - A 3D printer with a pen mount (Marlin or ADVi3++ Z-axis pen lift) or a GRBL servo pen plotter.
  - A USB cable to stream directly, or an SD card if you prefer exporting `.gcode` and printing offline.
  - Paper taped or clipped flat to the build plate.
- **Software:**
  - The standalone builds for Linux, Windows, and macOS run out of the box with no Python setup needed.
  - If you have an NVIDIA GPU with CUDA drivers, ONNX tracing will use it automatically and fall back to CPU if not.
  - Installing `potrace` on your `PATH` is optional. If it is there, you get Inkscape-grade smooth Bezier outlines, and if it is missing, the app falls back to built-in OpenCV line-art tracing.

## What It Actually Does

- **ONNX Neural Ink and Background Removal:** Uses `Informative Drawings` for clean foreground line art and `U2-Net-P` (`u2netp.onnx`) to strip messy backgrounds down to pure white. Both models download once on first use.
- **Photo Engraving and Cel Colouring:** Real photos get cumulative multi-angle cross-hatching mapped to pixel luminance, while anime or illustration artwork can be split with CIELAB k-means colour clustering or Colour-by-Number regions.
- **Named Vectorizer Presets:** Save your own slider and checkbox recipes into `user_config.json` instead of re-tuning every time, or start from the built-in `Photo Portrait` preset.
- **Modular Shading Patterns (`PatternRegistry`):** Pick between Continuous Squiggle, Serpentine Hatch, Standard Hatch, Cross-Hatch, and Solid Fill. Everything clips cleanly inside `shapely` inset boundaries so shading does not bleed over outlines.
- **Swappable G-Code Dialects (`DialectRegistry`):** Switch between `Marlin (Z-Axis)`, `GRBL (Servo M3/M5)`, and `Custom Template` profiles depending on your machine.
- **Direct USB Serial Streaming:** Auto-detects serial ports with `pyserial` and streams on a background `QThread` with Marlin `ok` handshaking, Pause/Resume, Cancel, Emergency Stop (`M112`), and interactive pen-swap pauses between colour layers. On Linux, it also works with a single-owner Unix socket serial bridge so touching the port does not freeze ADVi3++ screens.
- **Interactive Bed Canvas and Editors:** Drag and scale multiple objects right on the 200x200 mm bed, toggle the OpenGL GPU viewport when files get dense, touch up pixels or paths in the built-in Image Editor and Vector Editor, and step back with a bounded Undo/Redo stack (`Ctrl+Z` / `Ctrl+Y`).
- **Built-in Calibration Tests:** Includes a 5-point bed levelling grid, a `Z_DRAW` pen-height step test, and a hatch-density test pattern.

## Installation and Building From Source

### Option A: Download and Run
Grab the pre-built standalone archive for Linux, Windows, or macOS from the [Latest Releases](https://github.com/AlexeyIvanovAI/PlotterSlicer/releases/latest) page:

1. Download the archive for your OS:
   - **Linux:** `PlotterSlicer-linux-x86_64.tar.gz`
   - **Windows:** `PlotterSlicer-windows-amd64.zip`
   - **macOS:** `PlotterSlicer-macos-arm64.zip` (or `x86_64`)
2. Extract it and launch `PlotterSlicer` (`PlotterSlicer.exe` on Windows, `PlotterSlicer.app` on macOS).
3. *(Optional)* Install `potrace` on your `PATH` if you want Bezier curve fitting for line art.
4. Downloaded ONNX models and `user_config.json` are saved automatically in your per-user app data folder.
5. Future releases (`v1.1.0+`) can be checked and installed directly from **Help -> Check for Updates...** (or **Global -> Updates**) without touching your config or models.

### Option B: Run or Compile From Source
Requires **Python 3.10+** (tested on Python 3.12). Setting it up is pretty straightforward:

```bash
git clone https://github.com/AlexeyIvanovAI/PlotterSlicer.git
cd PlotterSlicer
python3 -m venv .venv
```

Activate the virtual environment:
- **Linux / macOS:** `source .venv/bin/activate`
- **Windows (PowerShell):** `.venv\Scripts\Activate.ps1`

Install the dependencies and run:
```bash
pip install -r requirements.txt
python main.py
```

You can also pass a file right into it on launch:
```bash
python main.py /path/to/drawing.svg
```

If you want to compile a standalone binary locally with PyInstaller:
```bash
pip install pyinstaller
python scripts/build.py --clean --archive
```
That spits out the executable under `dist/PlotterSlicer/` (or `dist/PlotterSlicer.app` on macOS) and packs a release archive under `dist/`.

## First Plot in 5 Steps

1. **Load a File:** Click `Open SVG / Image` to drop your artwork onto the 200x200 mm bed.
2. **Trace It:** In the `Objects` tab, pick a preset (starts on `default`) or toggle the trace passes you want, then click `Trace Image` (or let `Auto-trace before Slice` run it automatically when you click `Slice`).
3. **Check Bed and Pen Heights:** In the `Global` tab, check your bed size, printable box, `Z_DRAW` (pen down height, default `1.4 mm`), and `Z_TRAVEL` (pen lift height, default `10.0 mm`).
4. **Slice:** Hit `Slice` to clip everything to the printable area, generate the shading, sort paths by nearest neighbour, and see the estimated plot time.
5. **Plot:** Pick your USB port and click `Start Plot (USB)` to stream live (direct USB serial streaming is the active workflow right now while SD card upload mode is temporarily paused; `Export G-Code` also saves a `.gcode` file).

## Project Layout and License

```text
PlotterSlicer/
|-- main.py                  # App entry point and window/icon setup
|-- PlotterSlicer.spec       # Cross-platform PyInstaller spec
|-- scripts/build.py         # Standalone build and archive script
|-- docs/images/             # Showcase photos for README
|-- assets/icons/            # App icons (.png, .ico, .icns)
|-- src/
|   |-- core/                # Settings, presets, config store, plate/history, G-code, optimizer, time estimator
|   |-- vision/              # ONNX neural ink and bg removal, Potrace, cel colour, photo engraving, exporters
|   |-- slicer/              # SVG parser, PatternRegistry shading, DialectRegistry, calibration, pipeline
|   |-- hardware/            # Serial port detector and threaded G-code streamer
|   |-- ui/                  # Qt6 main window, 2D bed canvas, settings sidebar, printer dock, editors
|-- tests/                   # Unit tests for presets, exports, history, dialects, patterns, portability
```

Licensed under the **GNU General Public License v3.0** (`LICENSE`). See `THIRD_PARTY_LICENSES.md` for dependency licenses.
