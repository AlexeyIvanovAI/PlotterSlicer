# @author Alexey Ivanov
"""Abstract ShadingPattern strategy and PatternRegistry for modular shading fills."""

from abc import ABC, abstractmethod
from collections import OrderedDict
from typing import List

from shapely.geometry import Polygon

from src.core.settings import PlotterSettings, Polyline


class ShadingPattern(ABC):
    """Base strategy for filling a single inset shapely Polygon with plotter strokes."""

    pattern_id:   str = ""
    display_name: str = ""

    @abstractmethod
    def generate(
        self,
        poly: Polygon,
        spacing_mm: float,
        angle_deg: float,
        settings: PlotterSettings,
    ) -> List[Polyline]:
        pass


class PatternRegistry:
    """Registry of named ShadingPattern strategies used by slicer and UI dropdowns."""

    def __init__(self):
        self._patterns: "OrderedDict[str, ShadingPattern]" = OrderedDict()

    def register(self, pattern: ShadingPattern) -> None:
        self._patterns[pattern.pattern_id] = pattern

    def get(self, pattern_id: str, fallback_id: str = "standard_hatch") -> ShadingPattern:
        if pattern_id in self._patterns:
            return self._patterns[pattern_id]
        if fallback_id in self._patterns:
            return self._patterns[fallback_id]
        return next(iter(self._patterns.values()))

    def list_patterns(self) -> List[ShadingPattern]:
        return list(self._patterns.values())
