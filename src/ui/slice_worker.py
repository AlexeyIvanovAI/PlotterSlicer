# @author Alexey Ivanov
"""Background QThread worker for plate slicing, hatching, clipping, and time estimation."""

from dataclasses import replace
from typing import Dict, List, Tuple

from PySide6.QtCore import QThread, Signal

from src.core.gcode import generate_gcode
from src.core.plate import BedObject, RegionHit, build_plate_job
from src.core.settings import PlotJob, PlotterSettings
from src.core.time_estimator import estimate_gcode_time


class SliceWorker(QThread):
    """Runs build_plate_job(slice_mode=True) + G-code time estimate off the UI thread."""

    finished_ok = Signal(object, object, object, object)  # job, obj_bounds, hits, estimate
    failed      = Signal(str)

    def __init__(
        self, objects: List[BedObject], settings: PlotterSettings, parent=None
    ):
        super().__init__(parent)
        self._objects  = list(objects)
        self._settings = replace(settings)

    def run(self) -> None:
        try:
            job, obj_bounds, hits = build_plate_job(
                self._objects, self._settings, slice_mode=True
            )
            gcode = generate_gcode(job, self._settings, include_skirt=True)
            est   = estimate_gcode_time(gcode, self._settings)
            self.finished_ok.emit(job, obj_bounds, hits, est)
        except Exception as exc:
            self.failed.emit(str(exc))
