"""Prediction caches.

We expose a small ``PredictionCache`` protocol with two implementations:

* :class:`RedisCache`  — production cache, TTL'd, network-shared.
* :class:`InMemoryCache` — fallback when Redis is unavailable; LRU.

Both cache the SHA-256 hash of the canonical-JSON input to avoid storing
huge keys, and serialize values with JSON.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from functools import lru_cache
from typing import Any, Optional, Protocol

from modelmesh.config import get_settings


class PredictionCache(Protocol):  # pragma: no cover - structural
    def get(self, key: str) -> Optional[Any]: ...
    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None: ...
    def delete(self, key: str) -> None: ...
    def clear(self) -> None: ...
    def stats(self) -> dict[str, int]: ...


def cache_key(model_name: str, version: str, inputs: Any) -> str:
    """Stable cache key: SHA-256(model:version:json(inputs))."""
    blob = f"{model_name}:{version}:{json.dumps(inputs, sort_keys=True, default=str)}"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class InMemoryCache:
    """A simple LRU cache used as the default in dev / tests."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self.max_keys = max_keys
        self._store: "OrderedDict[str, Any]" = OrderedDict()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Optional[Any]:
        if key in self._store:
            self._store.move_to_end(key)
            self._hits += 1
            return self._store[key]
        self._misses += 1
        return None

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        self._store[key] = value
        self._store.move_to_end(key)
        while len(self._store) > self.max_keys:
            self._store.popitem(last=False)

    def delete(self, key: str) -> None:
        self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()
        self._hits = 0
        self._misses = 0

    def stats(self) -> dict[str, int]:
        return {"hits": self._hits, "misses": self._misses, "size": len(self._store)}


class RedisCache:
    """Redis-backed cache. Falls back to no-op on connection error."""

    def __init__(self, url: str, default_ttl: int = 300) -> None:
        import redis

        self.url = url
        self.default_ttl = default_ttl
        self._client = redis.Redis.from_url(url, decode_responses=True)
        self._hits = 0
        self._misses = 0

    def _ping_ok(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def get(self, key: str) -> Optional[Any]:
        try:
            v = self._client.get(key)
        except Exception:
            self._misses += 1
            return None
        if v is None:
            self._misses += 1
            return None
        self._hits += 1
        try:
            return json.loads(v)
        except Exception:
            return v

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl = int(ttl if ttl is not None else self.default_ttl)
        try:
            self._client.setex(key, ttl, json.dumps(value, default=str))
        except Exception:
            pass

    def delete(self, key: str) -> None:
        try:
            self._client.delete(key)
        except Exception:
            pass

    def clear(self) -> None:
        try:
            self._client.flushdb()
        except Exception:
            pass

    def stats(self) -> dict[str, int]:
        return {"hits": self._hits, "misses": self._misses}


@lru_cache(maxsize=1)
def get_cache() -> PredictionCache:
    settings = get_settings()
    if settings.redis_url:
        try:
            cache = RedisCache(settings.redis_url, default_ttl=settings.cache_ttl_seconds)
            if cache._ping_ok():
                return cache
        except Exception:
            pass
    return InMemoryCache(max_keys=settings.cache_max_keys)
