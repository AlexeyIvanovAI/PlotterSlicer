# @author Alexey Ivanov
"""Modular shading pattern registry package."""

from src.slicer.patterns.base import PatternRegistry, ShadingPattern
from src.slicer.patterns.builtin import DEFAULT_PATTERN_REGISTRY

__all__ = ["ShadingPattern", "PatternRegistry", "DEFAULT_PATTERN_REGISTRY"]
