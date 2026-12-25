# @author Alexey Ivanov
"""Pure NumPy/OpenCV raster editor engine with undo/redo, brush, flood fill, shapes, cut, and crop."""

from typing import List, Tuple

import cv2
import numpy as np

RgbColor = Tuple[int, int, int]


class RasterEditorState:
    """In-memory non-destructive RGB image buffer with bounded undo/redo history."""

    def __init__(self, rgb: np.ndarray, max_history: int = 25):
        self.rgb:         np.ndarray       = np.ascontiguousarray(rgb.copy(), dtype=np.uint8)
        self.max_history: int              = max(1, int(max_history))
        self._undo:       List[np.ndarray] = []
        self._redo:       List[np.ndarray] = []

    @property
    def height(self) -> int:
        return int(self.rgb.shape[0])

    @property
    def width(self) -> int:
        return int(self.rgb.shape[1])

    def can_undo(self) -> bool:
        return len(self._undo) > 0

    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def push_snapshot(self) -> None:
        self._undo.append(self.rgb.copy())
        if len(self._undo) > self.max_history:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo: return False
        self._redo.append(self.rgb.copy())
        self.rgb = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo: return False
        self._undo.append(self.rgb.copy())
        self.rgb = self._redo.pop()
        return True

    def _clamp_pt(self, x: int, y: int) -> Tuple[int, int]:
        return (max(0, min(self.width - 1, int(x))), max(0, min(self.height - 1, int(y))))

    def sample_pixel(self, x: int, y: int) -> RgbColor:
        cx, cy = self._clamp_pt(x, y)
        px     = self.rgb[cy, cx]
        return (int(px[0]), int(px[1]), int(px[2]))

    def draw_stroke(
        self, p0: Tuple[int, int], p1: Tuple[int, int], color: RgbColor, size: int
    ) -> None:
        thickness = max(1, int(size))
        cv2.line(self.rgb, (int(p0[0]), int(p0[1])), (int(p1[0]), int(p1[1])), color, thickness, lineType=cv2.LINE_AA)

    def flood_fill(self, x: int, y: int, color: RgbColor, tolerance: int = 24) -> None:
        cx, cy = self._clamp_pt(x, y)
        self.push_snapshot()
        tol  = max(0, min(80, int(tolerance)))
        mask = np.zeros((self.height + 2, self.width + 2), dtype=np.uint8)
        work = np.ascontiguousarray(self.rgb)
        cv2.floodFill(work, mask, (cx, cy), color, (tol, tol, tol), (tol, tol, tol), flags=4)
        self.rgb = work

    def draw_shape(
        self,
        kind: str,
        p0: Tuple[int, int],
        p1: Tuple[int, int],
        color: RgbColor,
        thickness: int,
        filled: bool = False,
    ) -> None:
        self.push_snapshot()
        x0, y0 = int(p0[0]), int(p0[1])
        x1, y1 = int(p1[0]), int(p1[1])
        thick  = -1 if (filled and kind != "line") else max(1, int(thickness))

        if kind == "line":
            cv2.line(self.rgb, (x0, y0), (x1, y1), color, max(1, int(thickness)), lineType=cv2.LINE_AA)
            return
        if kind == "rect":
            cv2.rectangle(self.rgb, (x0, y0), (x1, y1), color, thick, lineType=cv2.LINE_AA)
            return
        if kind == "ellipse":
            cx = (x0 + x1) // 2
            cy = (y0 + y1) // 2
            rx = max(1, abs(x1 - x0) // 2)
            ry = max(1, abs(y1 - y0) // 2)
            cv2.ellipse(self.rgb, (cx, cy), (rx, ry), 0.0, 0.0, 360.0, color, thick, lineType=cv2.LINE_AA)

    def _norm_rect(self, x0: int, y0: int, x1: int, y1: int) -> Tuple[int, int, int, int]:
        lx = max(0, min(self.width, min(int(x0), int(x1))))
        rx = max(0, min(self.width, max(int(x0), int(x1))))
        ty = max(0, min(self.height, min(int(y0), int(y1))))
        by = max(0, min(self.height, max(int(y0), int(y1))))
        return (lx, ty, rx, by)

    def cut_rect(
        self, x0: int, y0: int, x1: int, y1: int, fill_rgb: RgbColor = (255, 255, 255)
    ) -> bool:
        lx, ty, rx, by = self._norm_rect(x0, y0, x1, y1)
        if rx - lx < 1 or by - ty < 1: return False
        self.push_snapshot()
        self.rgb[ty:by, lx:rx] = fill_rgb
        return True

    def crop_rect(self, x0: int, y0: int, x1: int, y1: int) -> bool:
        lx, ty, rx, by = self._norm_rect(x0, y0, x1, y1)
        if rx - lx < 8 or by - ty < 8: return False
        self.push_snapshot()
        self.rgb = np.ascontiguousarray(self.rgb[ty:by, lx:rx].copy(), dtype=np.uint8)
        return True
