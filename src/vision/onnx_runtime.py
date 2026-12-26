# @author Alexey Ivanov
"""Shared ONNX Runtime provider selection with automatic GPU (CUDA/ROCm) -> CPU fallback."""

from typing import List, Optional

_LOGGED_PROVIDER: Optional[str] = None


def get_onnx_providers() -> List[str]:
    """Return preferred ONNX Runtime providers (CUDA / ROCm if available, else CPU)."""
    try:
        import onnxruntime as ort
        avail = set(ort.get_available_providers())
    except Exception:
        return ["CPUExecutionProvider"]

    if "CUDAExecutionProvider" in avail:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if "ROCMExecutionProvider" in avail:
        return ["ROCMExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def create_onnx_session(model_path: str):
    """Create an ONNX InferenceSession using the best available provider and log once."""
    global _LOGGED_PROVIDER
    try:
        import onnxruntime as ort
    except ImportError:
        return None

    providers = get_onnx_providers()
    try:
        sess = ort.InferenceSession(model_path, providers=providers)
    except Exception:
        sess = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])

    active = sess.get_providers()[0] if sess.get_providers() else "CPUExecutionProvider"
    if _LOGGED_PROVIDER != active:
        _LOGGED_PROVIDER = active
        print(f"ONNX Runtime active provider: {active}")
    return sess
