# @author Alexey Ivanov
"""CPU-only ONNX subject isolation / background removal using U2-Net-P (Apache-2.0)."""

from pathlib import Path
from typing import Optional, Tuple
import urllib.request

import cv2
import numpy as np

from src.core.paths import get_models_dir, resource_path

MODEL_FILENAME = "u2netp.onnx"
MODEL_URL      = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
MODEL_DIR      = get_models_dir()
MODEL_PATH     = MODEL_DIR / MODEL_FILENAME

_MEAN    = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD     = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_SESSION = None


def ensure_u2netp_downloaded(timeout_sec: float = 25.0) -> Optional[Path]:
    """Return bundled/cached u2netp.onnx model, downloading once if missing."""
    bundled = resource_path(f"models/{MODEL_FILENAME}")
    if bundled.is_file() and bundled.stat().st_size > 1_000_000:
        return bundled
    if MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > 1_000_000:
        return MODEL_PATH

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = MODEL_PATH.with_suffix(".onnx.tmp")
    try:
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "PlotterSlicer/1.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp, open(tmp_path, "wb") as out:
            out.write(resp.read())
        tmp_path.replace(MODEL_PATH)
        return MODEL_PATH
    except Exception as exc:
        print(f"U2-Net-P download failed ({exc}); skipping background removal.")
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return None


def _get_session():
    global _SESSION
    if _SESSION is not None:
        return _SESSION
    path = ensure_u2netp_downloaded()
    if path is None:
        return None
    from src.vision.onnx_runtime import create_onnx_session
    _SESSION = create_onnx_session(str(path))
    return _SESSION


def remove_background_with_mask(
    rgb: np.ndarray, cutoff: float = 0.45
) -> Tuple[np.ndarray, np.ndarray]:
    """Isolate foreground subject via U2-Net-P and return (white_composited_rgb, binary_fg_mask)."""
    h, w = rgb.shape[:2]
    sess = _get_session()
    if sess is None:
        return rgb, np.full((h, w), 255, dtype=np.uint8)

    small    = cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    normed   = (small - _MEAN) / _STD
    inp      = np.transpose(normed, (2, 0, 1))[None, ...].astype(np.float32)

    in_name  = sess.get_inputs()[0].name
    out_name = sess.get_outputs()[0].name
    pred     = sess.run([out_name], {in_name: inp})[0][0, 0]

    p_min, p_max = float(pred.min()), float(pred.max())
    sal = (pred - p_min) / max(1e-6, p_max - p_min)
    sal = cv2.resize(sal, (w, h), interpolation=cv2.INTER_CUBIC)

    thr    = max(0.05, min(0.95, float(cutoff)))
    binary = (sal >= thr).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    alpha = cv2.GaussianBlur(binary.astype(np.float32) / 255.0, (0, 0), 1.5)[..., None]
    out   = rgb.astype(np.float32) * alpha + 255.0 * (1.0 - alpha)
    return np.clip(np.round(out), 0, 255).astype(np.uint8), binary


def remove_background_to_white(rgb: np.ndarray, cutoff: float = 0.45) -> np.ndarray:
    """Isolate foreground subject via U2-Net-P and composite cleanly onto pure white."""
    out, _ = remove_background_with_mask(rgb, cutoff=cutoff)
    return out
