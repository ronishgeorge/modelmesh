"""ONNX runtime adapter (optional dependency)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np


class OnnxAdapter:
    framework = "onnx"
    extension = ".onnx"

    def __init__(self) -> None:
        try:
            import onnxruntime  # noqa: F401
        except ImportError as exc:  # pragma: no cover
            raise ImportError(
                "onnxruntime is required for OnnxAdapter. Install with `pip install onnxruntime`."
            ) from exc

    def save(self, model_bytes: bytes, path: Path) -> Path:
        path = Path(path).with_suffix(self.extension)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            f.write(model_bytes)
        return path

    def load(self, path: Path) -> Any:
        import onnxruntime as ort

        return ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])

    def predict(self, session: Any, inputs: Any) -> Any:
        feeds = {session.get_inputs()[0].name: np.asarray(inputs, dtype=np.float32)}
        return session.run(None, feeds)[0]
