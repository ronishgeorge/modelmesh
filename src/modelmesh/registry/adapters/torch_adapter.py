"""PyTorch model adapter (optional dependency)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class TorchAdapter:
    framework = "torch"
    extension = ".pt"

    def __init__(self) -> None:
        try:
            import torch  # noqa: F401
        except ImportError as exc:  # pragma: no cover - exercised when torch is missing
            raise ImportError(
                "PyTorch is required for TorchAdapter. Install with `pip install torch`."
            ) from exc

    def save(self, model: Any, path: Path) -> Path:
        import torch

        path = Path(path).with_suffix(self.extension)
        path.parent.mkdir(parents=True, exist_ok=True)
        # We save the whole module so it can be loaded without re-defining the class.
        torch.save(model, path)
        return path

    def load(self, path: Path) -> Any:
        import torch

        model = torch.load(Path(path), map_location="cpu")
        if hasattr(model, "eval"):
            model.eval()
        return model

    def predict(self, model: Any, inputs: Any) -> Any:
        import torch

        with torch.no_grad():
            if not isinstance(inputs, torch.Tensor):
                inputs = torch.as_tensor(inputs, dtype=torch.float32)
            out = model(inputs)
        return out.cpu().numpy() if hasattr(out, "cpu") else out
