"""Framework adapters for serializing / loading models."""

from modelmesh.registry.adapters.sklearn_adapter import SklearnAdapter

__all__ = ["SklearnAdapter", "get_adapter"]


def get_adapter(framework: str):
    """Return an adapter instance by framework name (case-insensitive)."""
    fw = framework.lower()
    if fw in ("sklearn", "scikit-learn", "scikit_learn"):
        return SklearnAdapter()
    if fw in ("torch", "pytorch"):
        from modelmesh.registry.adapters.torch_adapter import TorchAdapter
        return TorchAdapter()
    if fw == "onnx":
        from modelmesh.registry.adapters.onnx_adapter import OnnxAdapter
        return OnnxAdapter()
    raise ValueError(f"Unknown framework: {framework!r}")
