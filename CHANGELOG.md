# PlotterSlicer Changelog

Actual update notes instead of a raw commit dump.

## v1.1.0

Updater is in. If you are still on `v1.0.0`, grab `v1.1.0` manually once and the app can handle `v1.2.0` and up from there.

### What's New
- **Built-in updater:** Check from `Help -> Check for Updates...` or leave startup checks on in `Global`. Standalone builds download, verify SHA-256, swap files safely, and leave `user_config.json`, `last_job_checkpoint.json`, and `models/` alone. Clean git clones run `git pull --ff-only`.
- **Both Mac builds:** Now ships `arm64` and `x86_64` alongside Linux and Windows. Switched Mac packing to `ditto`, which cut the `arm64` zip roughly in half.
- **Import loading bar:** Big images and SVGs load in the background with a real progress bar instead of locking up the window.
- **Explicit `Trace Image` & `Auto-trace before Slice`:** Renamed `Re-Trace Image` to `Trace Image`, and tweaking sliders won't trigger a surprise re-trace anymore. `Slice` auto-traces dirty images by default, or uncheck the toggle to run them separately.
- **Non-blocking Plot & Export:** `Start Plot (USB)` and `Export G-code` now slice in the background instead of freezing the UI.

### Presets & Quality
- **All 10 presets actually ship now:** Added the 3 that were stuck in local config (`default` is now at the top, `doublecats` and a few old duplicates are gone). Existing `user_config.json` files keep your calibration and custom presets.
- **Finer `_hd` presets & RGB weights:** Tuned the `_hd` presets for 0.5 mm pens, and `Deep Blacks` actually uses your R/G/B weights now so dark subjects stop blending into dark coloured backgrounds.
- **Layered Auto B&W & auto-sizing sidebar:** Checked layers plot one layer at a time with `; LAYER:` comments instead of getting blended together, and the `Objects` tab widens automatically so nothing clips behind a horizontal scrollbar.

### Fixes
- **Killed `M0`/`M00`/`M600` hangs:** Colour swaps pause on the host side (`M400` + `M117` + `;@PEN_SWAP`), custom templates strip stray `M0`/`M00`/`M600`, and the `Pen Change Pause (Host)` checkbox actually works now.
- **Cleaner plotting:** Auto B&W stays single-pen (zero swaps), resuming lifts to `z_travel_mm` before moving back in XY, and new plots flush stale serial buffers first.
- **Log & checkpoint cleanup:** Untracked and ignored `last_job_checkpoint.json`. Logs and checkpoints overwrite or cap cleanly so nothing grows forever.

### Still Rough
- **SD card mode is commented out:** Direct USB serial streaming only for now.
- **`Photo Portrait (alpha)` and `Colour Anime (alpha)`:** Still suck right now ngl, left them marked `(alpha)` until I fix them.
- **Hardware check & Mac warnings:** Offline tests pass (64 passed, 9 skipped), though run a tiny 2-colour test before a huge multi-colour plot. Mac builds are unsigned, so use right-click -> Open on first launch.
- **Licence:** Still `GPL-3.0`.

Full Changelog: [https://github.com/AlexeyIvanovAI/PlotterSlicer/compare/v1.0.0...v1.1.0](https://github.com/AlexeyIvanovAI/PlotterSlicer/compare/v1.0.0...v1.1.0)
