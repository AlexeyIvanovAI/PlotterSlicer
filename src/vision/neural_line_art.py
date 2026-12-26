# @author Alexey Ivanov
"""CPU-only ONNX neural line-art extractor using Informative Drawings (MIT)."""

from pathlib import Path
from typing import Optional
import urllib.request

import cv2
import numpy as np

from src.core.paths import get_models_dir, resource_path

MODEL_FILENAME = "informative_drawings_line_art.onnx"
MODEL_URL      = "https://huggingface.co/rocca/informative-drawings-line-art-onnx/resolve/main/model.onnx"
MODEL_DIR      = get_models_dir()
MODEL_PATH     = MODEL_DIR / MODEL_FILENAME

_SESSION = None


def ensure_model_downloaded(timeout_sec: float = 25.0) -> Optional[Path]:
    """Return bundled/cached Informative Drawings ONNX model, downloading once if missing."""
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
        print(f"Neural ink model download failed ({exc}); falling back to OpenCV.")
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        return None


def _get_session():
    global _SESSION
    if _SESSION is not None:
        return _SESSION
    path = ensure_model_downloaded()
    if path is None:
        return None
    from src.vision.onnx_runtime import create_onnx_session
    _SESSION = create_onnx_session(str(path))
    return _SESSION


def extract_neural_ink_gray(rgb: np.ndarray) -> Optional[np.ndarray]:
    """Return uint8 grayscale sketch (0=ink, 255=paper) at rgb.shape[:2], or None if unavailable."""
    sess = _get_session()
    if sess is None:
        return None

    h, w  = rgb.shape[:2]
    scale = min(1.0, 960.0 / float(max(h, w)))
    nw    = max(16, (int(w * scale) // 8) * 8)
    nh    = max(16, (int(h * scale) // 8) * 8)
    work  = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA) if (nw != w or nh != h) else rgb

    inp   = np.transpose(work.astype(np.float32) / 255.0, (2, 0, 1))[None, ...]
    out   = sess.run(["output"], {"input": inp})[0][0, 0]
    gray  = np.clip(out * 255.0, 0.0, 255.0).astype(np.uint8)
    if gray.shape != (h, w):
        gray = cv2.resize(gray, (w, h), interpolation=cv2.INTER_CUBIC)
    return gray


def extract_neural_ink_mask(rgb: np.ndarray, sensitivity: int = 7) -> Optional[np.ndarray]:
    """Return binary uint8 ink mask (255=ink, 0=bg) at rgb.shape[:2], or None if unavailable."""
    gray = extract_neural_ink_gray(rgb)
    if gray is None:
        return None
    sens   = max(1, min(15, int(sensitivity)))
    cutoff = max(120, min(245, 175 + sens * 4))
    return (gray < cutoff).astype(np.uint8) * 255
