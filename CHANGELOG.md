# PlotterSlicer Changelog

All notable updates live here. Auto-generated commit dumps are fine for robots, less fun for actual humans.

## v1.1.0

Good news first: PlotterSlicer finally has an in-app updater. Bad news: if you are on `v1.0.0`, your copy does not have one yet, so you have to grab `v1.1.0` manually once and then let the app handle `v1.2.0` and up. Fair trade.

### New Stuff
- **In-app updater (stdlib only, zero new pip deps):** Open `Help -> Check for Updates...` or leave the startup check on in the `Global` tab (you can skip a version or turn the startup check off anytime). On standalone builds, it grabs the matching archive for your OS and CPU, checks the SHA-256 digest when GitHub includes one, safely unpacks it (`ditto` on macOS, `filter="data"` on Linux, zip-slip checks on Windows), swaps files in a detached helper script with rollback, and keeps your `user_config.json`, `last_job_checkpoint.json`, and `models/` folder intact. On clean git clones, it offers `git pull --ff-only` and refuses to clobber dirty working trees.
- **Both Mac architectures now ship:** Releases now build both `PlotterSlicer-macos-arm64.zip` (Apple Silicon) and `PlotterSlicer-macos-x86_64.zip` (Intel, packed with `ditto` so symlinked Qt frameworks do not balloon the zip), right alongside `PlotterSlicer-linux-x86_64.tar.gz` and `PlotterSlicer-windows-amd64.zip`.
- **Real import progress bar:** Dropping in a big raster photo or SVG now runs on a background `ImportWorker` thread with a live status bar progress bar instead of freezing the window and making you guess if it died. It also shows an untraced preview instead of running a surprise trace on import.
- **Explicit `Trace Image` workflow:** Renamed `Re-Trace Image` to `Trace Image` and stopped nudging a slider from kicking off a full re-trace automatically. Selecting a premade preset auto-applies its checkboxes and values right away (the `Apply` button is still hanging out for now), and nothing actually re-traces until you press `Trace Image`.
- **`Auto-trace before Slice` toggle:** Turned on by default because forgetting to hit `Trace Image` before `Slice` happens way too often. Uncheck it when you want those two buttons completely independent.
- **Non-blocking `Start Plot (USB)` and `Export G-code`:** Clicking either one from Prepare mode now chains through background `SliceWorker` instead of locking up the UI thread on dense photos.

### Presets & Plotting Quality
- **All 10 built-in presets actually ship in the repo now:** Previously three of them were stuck in a local gitignored config, so a fresh clone only saw 7. You now get all 10 right out of the box: `default` (renamed from `Chebureki` and moved to the top), `Photo Portrait (alpha)`, `Colour Anime (alpha)`, `flow_field_hd`, `wave_scanlines_hd`, `spiral_halftone_hd`, `topo_contours_hd`, `Black & White Manga(best)`, `focusOnTarget+Background`, and `OnlyTarget`.
- **Cut the clutter:** Deleted `doublecats`, the older plain `Black & White Manga`, `Black & White Manga (Audited)`, and `JolleCatBest`. If you are upgrading from `v1.0.0`, your existing `user_config.json` keeps your `pen_speeds`, `bed_scaling`, and custom presets untouched (which also means old preset names stay in your personal JSON until you delete them).
- **Tighter `_hd` presets for 0.5 mm gel pens:** Tuned `flow_field_hd`, `wave_scanlines_hd`, `spiral_halftone_hd`, and `topo_contours_hd` for fine pens like a 0.5 mm Muji (~0.40-0.45 mm real stroke width) instead of leaving chunky zoomed-in squiggles.
- **RGB channel weights actually reach `Deep Blacks` now:** `extract_deep_blacks_layer_and_mask` used to ignore your R/G/B weights and secretly run `cv2.COLOR_RGB2GRAY`. So on a photo of a black cat sitting in front of a dark green Christmas tree, boosting green lightened the tree in the wave pass while `Deep Blacks` cheerfully fused cat and tree into one black blob. Fixed.
- **Layered `Auto Black_White (Single Pen)` plotting:** Stopped tossing every checked texture into one giant nearest-neighbour blender. Layers now plot strictly one layer at a time with `; LAYER:` comments in the G-code (travel optimization runs inside each layer, never across them), fine passes run before heavy fills like `Deep Blacks`, and you can reorder passes with the Up/Down buttons.
- **Sidebar auto-resizes per tab:** Switching between `Global` and `Objects` adjusts the panel width so `RGB Weights` and slider boxes actually fit without that miserable horizontal scrollbar.

### Bug Fixes (The Stuff That Ruined Plots)
- **Killed `M0` / `M00` / `M600` hangs on cold pen plotters:** `MarlinZAxisDialect` and `GrblServoDialect` now handle colour swaps on the host side using `M400`, `M117`, and `;@PEN_SWAP`, and `CustomTemplateDialect` strips stray `M0`, `M00`, and `M600` commands from older configs.
- **The `Pen Change Pause` checkbox actually listens now:** Renamed it from `Pen Change Pause (M0)` to `Pen Change Pause (Host)` and wired it into `pen_swap` so unchecking it really does turn swaps off.
- **Auto B&W emits zero colour swaps:** Single-pen monochrome jobs stay single-pen from start to finish. No more surprise mid-plot pause asking you to swap black for black.
- **Safer resume travel:** After resuming from a colour swap, the plotter lifts to `z_travel_mm` before moving back in XY so it stops dragging an ugly line straight across your drawing.
- **Fresh plot starts flush stale serial state:** Starting a new job resets queues and drains stale RX/TX bytes so an old plot does not hijack a new upload.
- **Bounded logs and untracked checkpoints:** Removed `last_job_checkpoint.json` from git and ignored it (it overwrites per job and stays around a few hundred bytes, `last_job.gcode` overwrites per job, `crash.log` rotates at 1 MB, and the UI serial log caps at 400 blocks).

### Known Issues (Dead to Rights)
- **SD card mode is temporarily commented out:** Direct USB serial streaming is the active path for now while the SD upload workflow takes a timeout.
- **`Photo Portrait (alpha)` and `Colour Anime (alpha)`:** Still labelled `(alpha)` for a reason. They work, they just need more tuning before I would frame the output.
- **Live serial colour-swap test:** The host-side pause/resume and `z_travel_mm` lift pass offline tests (64 passed, 9 skipped for disabled SD mode), though if you are running a multi-colour plot on real hardware, do a 2-minute test square first before trusting a huge run.
- **Unsigned macOS builds:** Both Mac zips are unsigned CI builds, so Gatekeeper will complain on first launch. Right-click -> Open (or allow it in Privacy & Security) handles it.
- **Solo-dev warning:** Still a handful of quiet fallback `except` blocks tucked around the codebase. If something weird pops up, check `crash.log` in your app data folder and open an issue.

### Licence
Still `GPL-3.0` (needed for bundling `potrace` and `PySide6`).

Full Changelog: [https://github.com/AlexeyIvanovAI/PlotterSlicer/compare/v1.0.0...v1.1.0](https://github.com/AlexeyIvanovAI/PlotterSlicer/compare/v1.0.0...v1.1.0)
