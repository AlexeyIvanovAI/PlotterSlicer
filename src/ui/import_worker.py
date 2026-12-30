# @author Alexey Ivanov
"""Background QThread worker for non-blocking raster and SVG file imports."""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal

from src.core.plate import BedObject, init_object_placement
from src.core.settings import PlotterSettings
from src.slicer.svg_parser import parse_svg
from src.vision.raster_tracer import _load_rgb_array


class ImportWorker(QThread):
    """Loads raster images or SVGs off the GUI thread with real stage progress."""

    progress        = Signal(int, str)
    finished_import = Signal(object, dict)  # (BedObject, metadata)
    failed          = Signal(str)

    def __init__(
        self,
        obj_id: int,
        path: str,
        settings: PlotterSettings,
        parent=None,
    ):
        super().__init__(parent)
        self._obj_id   = obj_id
        self._path     = path
        self._settings = settings

    def run(self) -> None:
        try:
            src = Path(self._path)
            self.progress.emit(5, f"Reading {src.name}...")
            if not src.is_file():
                raise FileNotFoundError(f"File not found: {self._path}")
            _ = src.read_bytes()
            self.progress.emit(15, f"Decoding {src.name}...")

            ext = src.suffix.lower()
            is_raster = ext != ".svg"
            if is_raster:
                obj, meta = self._import_raster(src)
            else:
                obj, meta = self._import_svg(src)

            self.progress.emit(85, "Updating bed preview...")
            self.finished_import.emit(obj, meta)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _import_raster(self, src: Path):
        rgb = _load_rgb_array(str(src))
        self.progress.emit(50, "Building object placement...")
        h, w = rgb.shape[:2]
        obj = BedObject(
            object_id=self._obj_id,
            name=src.name,
            source_path=str(src),
            is_raster=True,
            raw_layers=[],
            preview_rgb=rgb,
            preview_size=(int(w), int(h)),
            trace_dirty=True,
        )
        init_object_placement(obj, self._settings)
        self.progress.emit(80, "Placed on bed...")
        return obj, {"is_raster": True, "size": (int(w), int(h))}

    def _import_svg(self, src: Path):
        layers = parse_svg(str(src), curve_steps=self._settings.curve_steps)
        if not layers:
            raise ValueError(f"No drawable vector paths found in {src.name}.")
        self.progress.emit(50, "Building object placement...")
        obj = BedObject(
            object_id=self._obj_id,
            name=src.name,
            source_path=str(src),
            is_raster=False,
            raw_layers=layers,
            trace_dirty=False,
        )
        init_object_placement(obj, self._settings)
        self.progress.emit(80, "Placed on bed...")
        return obj, {"is_raster": False, "layers": len(layers)}
