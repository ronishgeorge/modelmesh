"""High-level inference engine.

The engine is a thin coordinator over:

* The :class:`ModelStore` (load artifact bytes)
* The :class:`PredictionCache` (skip work when possible)
* The framework adapter (run the actual ``predict``)

Loaded models are kept in a small in-memory LRU so the first call pays
the deserialization cost and subsequent calls are fast.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Optional, Tuple

from modelmesh.config import get_settings
from modelmesh.inference.cache import cache_key, get_cache
from modelmesh.observability.metrics import (
    cache_events,
    prediction_latency,
    predictions_total,
)
from modelmesh.registry.store import ModelStore, get_store


@dataclass
class InferenceResult:
    model_name: str
    version: str
    prediction: Any
    latency_ms: float
    cache_hit: bool = False
    variant: Optional[str] = None
    extras: dict = field(default_factory=dict)


class _ModelLRU:
    """Tiny LRU keyed by (name, version)."""

    def __init__(self, max_items: int = 16) -> None:
        self.max_items = max_items
        self._store: "OrderedDict[Tuple[str, str], Tuple[str, Any]]" = OrderedDict()

    def get(self, name: str, version: str) -> Optional[Tuple[str, Any]]:
        key = (name, version)
        if key in self._store:
            self._store.move_to_end(key)
            return self._store[key]
        return None

    def put(self, name: str, version: str, framework: str, model: Any) -> None:
        key = (name, version)
        self._store[key] = (framework, model)
        self._store.move_to_end(key)
        while len(self._store) > self.max_items:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()


class InferenceEngine:
    """Loads, caches, and runs models. Async-safe."""

    def __init__(
        self,
        store: Optional[ModelStore] = None,
        cache=None,
        loaded_max: int = 16,
    ) -> None:
        self.store = store or get_store()
        self.cache = cache or get_cache()
        self._loaded = _ModelLRU(max_items=loaded_max)
        self._lock = asyncio.Lock()

    async def load(self, name: str, version: str, framework: str, artifact_path: str) -> None:
        async with self._lock:
            if self._loaded.get(name, version) is None:
                model = self.store.load(framework, artifact_path)
                self._loaded.put(name, version, framework, model)

    async def predict(
        self,
        name: str,
        version: str,
        framework: str,
        artifact_path: str,
        inputs: Any,
        variant: Optional[str] = None,
        use_cache: bool = True,
    ) -> InferenceResult:
        start = time.perf_counter()
        # 1) Cache lookup
        ckey = cache_key(name, version, inputs)
        if use_cache:
            hit = self.cache.get(ckey)
            if hit is not None:
                latency = (time.perf_counter() - start) * 1000
                cache_events.labels(model=name, event="hit").inc()
                predictions_total.labels(model=name, version=version, status="ok").inc()
                prediction_latency.labels(model=name, version=version).observe(latency / 1000.0)
                return InferenceResult(
                    model_name=name,
                    version=version,
                    prediction=hit,
                    latency_ms=latency,
                    cache_hit=True,
                    variant=variant,
                )
            cache_events.labels(model=name, event="miss").inc()

        # 2) Ensure model is loaded
        await self.load(name, version, framework, artifact_path)
        entry = self._loaded.get(name, version)
        assert entry is not None
        fw, model = entry

        # 3) Run prediction off the event loop
        loop = asyncio.get_event_loop()
        try:
            raw = await loop.run_in_executor(None, self.store.predict, fw, model, inputs)
        except Exception:
            predictions_total.labels(model=name, version=version, status="error").inc()
            raise
        prediction = self._to_jsonable(raw)
        latency = (time.perf_counter() - start) * 1000
        predictions_total.labels(model=name, version=version, status="ok").inc()
        prediction_latency.labels(model=name, version=version).observe(latency / 1000.0)

        if use_cache:
            self.cache.set(ckey, prediction)

        return InferenceResult(
            model_name=name,
            version=version,
            prediction=prediction,
            latency_ms=latency,
            cache_hit=False,
            variant=variant,
        )

    @staticmethod
    def _to_jsonable(obj: Any) -> Any:
        """Normalize numpy / torch outputs to vanilla Python."""
        try:
            import numpy as np

            if isinstance(obj, np.ndarray):
                return obj.tolist()
            if isinstance(obj, (np.floating, np.integer)):
                return obj.item()
        except ImportError:
            pass
        if isinstance(obj, list):
            return [InferenceEngine._to_jsonable(x) for x in obj]
        return obj

    def evict(self, name: str, version: str) -> None:
        """Drop a loaded model from memory."""
        self._loaded._store.pop((name, version), None)


@lru_cache(maxsize=1)
def get_engine() -> InferenceEngine:
    _ = get_settings()  # ensures config is built
    return InferenceEngine()
