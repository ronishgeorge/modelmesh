"""ModelMesh — distributed ML model serving platform.

A self-hosted, framework-agnostic inference platform with:

* A versioned model registry (sklearn / PyTorch / ONNX)
* Canary, shadow, and full deployments with automatic rollback
* Redis-backed prediction caching and dynamic batching
* Prometheus metrics + structured logging
* A Python SDK and a Stripe-style REST API
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
