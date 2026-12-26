# @author Alexey Ivanov
"""Memory-safe bounded Undo/Redo history stack for BedObject state."""

from collections import deque
from dataclasses import dataclass
import pickle
from typing import Deque, List, Optional, Tuple
import zlib

import numpy as np

from src.core.settings import ColourLayer


@dataclass
class ObjectSnapshot:
    """Compressed snapshot of mutable BedObject state (never copies source image on disk)."""

    center_x_mm:      float
    center_y_mm:      float
    scale:            float
    locked:           bool
    visible:          bool
    auto_bw:          bool
    plot_numbers:     bool
    layers_blob:      bytes
    edited_rgb_blob:  Optional[bytes]                 = None
    edited_rgb_shape: Optional[Tuple[int, int, int]]  = None


def capture_object_snapshot(obj) -> ObjectSnapshot:
    """Serialize mutable object fields + compressed layers/edited_rgb into an ObjectSnapshot."""
    layers_blob = zlib.compress(pickle.dumps(obj.raw_layers, protocol=pickle.HIGHEST_PROTOCOL), level=1)
    rgb_blob:  Optional[bytes]                = None
    rgb_shape: Optional[Tuple[int, int, int]] = None
    if obj.edited_rgb is not None:
        arr       = np.ascontiguousarray(obj.edited_rgb, dtype=np.uint8)
        rgb_blob  = zlib.compress(arr.tobytes(), level=1)
        rgb_shape = (int(arr.shape[0]), int(arr.shape[1]), int(arr.shape[2]))

    return ObjectSnapshot(
        center_x_mm=float(obj.center_x_mm),
        center_y_mm=float(obj.center_y_mm),
        scale=float(obj.scale),
        locked=bool(obj.locked),
        visible=bool(obj.visible),
        auto_bw=bool(obj.auto_bw),
        plot_numbers=bool(obj.plot_numbers),
        layers_blob=layers_blob,
        edited_rgb_blob=rgb_blob,
        edited_rgb_shape=rgb_shape,
    )


def restore_object_snapshot(obj, snap: ObjectSnapshot) -> None:
    """Restore a BedObject in-place from an ObjectSnapshot."""
    obj.center_x_mm  = snap.center_x_mm
    obj.center_y_mm  = snap.center_y_mm
    obj.scale        = snap.scale
    obj.locked       = snap.locked
    obj.visible      = snap.visible
    obj.auto_bw      = snap.auto_bw
    obj.plot_numbers = snap.plot_numbers

    layers: List[ColourLayer] = pickle.loads(zlib.decompress(snap.layers_blob))
    obj.raw_layers = layers

    if snap.edited_rgb_blob is not None and snap.edited_rgb_shape is not None:
        raw = zlib.decompress(snap.edited_rgb_blob)
        obj.edited_rgb = np.frombuffer(raw, dtype=np.uint8).reshape(snap.edited_rgb_shape).copy()
    else:
        obj.edited_rgb = None


class HistoryStack:
    """Bounded Undo/Redo stack using deque(maxlen=20) with explicit reference cleanup."""

    def __init__(self, maxlen: int = 20):
        self.maxlen = max(1, int(maxlen))
        self._undo: Deque[ObjectSnapshot] = deque(maxlen=self.maxlen)
        self._redo: Deque[ObjectSnapshot] = deque(maxlen=self.maxlen)

    def can_undo(self) -> bool:
        return len(self._undo) > 0

    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def undo_depth(self) -> int:
        return len(self._undo)

    def redo_depth(self) -> int:
        return len(self._redo)

    def push(self, obj) -> None:
        """Record obj's current state before a mutation and clear the redo stack."""
        self._undo.append(capture_object_snapshot(obj))
        self._redo.clear()

    def undo(self, obj) -> bool:
        """Restore the previous snapshot onto obj, pushing current state onto redo."""
        if not self._undo:
            return False
        self._redo.append(capture_object_snapshot(obj))
        restore_object_snapshot(obj, self._undo.pop())
        return True

    def redo(self, obj) -> bool:
        """Re-apply the next snapshot onto obj, pushing current state onto undo."""
        if not self._redo:
            return False
        self._undo.append(capture_object_snapshot(obj))
        restore_object_snapshot(obj, self._redo.pop())
        return True

    def clear(self) -> None:
        """Drop all stored snapshot references to prevent memory leaks."""
        self._undo.clear()
        self._redo.clear()
