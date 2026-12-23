# PlotterSlicer

Open-source 2D pen plotter slicer desktop application inspired by OrcaSlicer, built for 2D plotters and converted 3D printers (such as the Monoprice Maker Select Plus / Wanhao Duplicator i3 Plus).

Licensed under the **GNU General Public License v3.0** (`LICENSE`). See `THIRD_PARTY_LICENSES.md` for dependency licenses.

## Features (Phase 1 MVP)
- **OrcaSlicer-Style Desktop UI (`PySide6`):** Left settings sidebar, interactive zoom/pan 2D bed canvas (default 200x200 mm grid with 150x150 mm printable guide and optional travel/skirt overlays), and right printer control dock.
- **Multi-Format Input:** Load `.svg` files directly (`svgelements` per-segment curve flattening and Y-axis inversion) or trace `.png`/`.jpg` images via OpenCV k-means colour segmentation and contour extraction, with standalone traced SVG export.
- **Shading & Hatching Engine:** Clipped polygon hatching (`shapely`) with configurable spacing (mm), angle (deg), and cross-hatching for darker regions.
- **Multi-Colour Layers & Pen-Swap Workflow:** Automatic colour grouping, layer enable/disable and reordering, plus interactive modal dialogs during streaming to calibrate `Z_DRAW` and swap pens between layers.
- **Direct Marlin Streaming & G-code Export:** USB-serial auto-detection (`pyserial`), background `QThread` streamer with Marlin `ok` handshake, live progress bar, Pause/Resume, Cancel, Emergency Stop (`M112`), and `.gcode` file export.

## Launch on Ubuntu
```bash
cd /home/alexey/Desktop/PlotterSlicer
.venv/bin/python main.py
```
You can also pass an SVG or image path directly:
```bash
.venv/bin/python main.py /path/to/drawing.svg
```
Note: If `printer-listener.service` (from PlotterBot) is holding `/dev/ttyUSB0`, stop it before plotting:
```bash
systemctl --user stop printer-listener
```

## Folder Structure
- `main.py` - Application entry point
- `src/core/` - Settings/data models (`settings.py`), bed scaling & nearest-neighbor optimizer (`optimizer.py`), Marlin G-code generator (`gcode.py`)
- `src/slicer/` - SVG parser (`svg_parser.py`), shapely hatching engine (`hatching.py`), unified slicing pipeline (`pipeline.py`)
- `src/vision/` - Raster k-means tracer (`raster_tracer.py`), traced SVG exporter (`svg_exporter.py`)
- `src/hardware/` - USB-serial port detector (`port_detector.py`), threaded Marlin streamer (`streamer.py`)
- `src/ui/` - Qt6 main window, 2D bed canvas, settings sidebar, printer dock, and pen-swap modal

## Phase 2 Ideas
- Persistent JSON printer/pen profiles (save/load custom `Z_DRAW`, speeds, and pen-width presets).
- Interactive bed placement (drag/scale/rotate artwork directly on the 2D canvas).
- Line-art centerline tracing (skeletonization) mode for thin-stroke PNG/JPEG sketches.
- Estimated plot time calculation and live toolhead position cursor on the 2D bed canvas during streaming.
