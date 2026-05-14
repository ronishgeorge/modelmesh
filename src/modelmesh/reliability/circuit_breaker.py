"""Circuit breaker pattern.

States and transitions::

    CLOSED  --(failures > threshold)-->     OPEN
    OPEN    --(recovery_seconds elapsed)--> HALF_OPEN
    HALF_OPEN --(success)-->                CLOSED
    HALF_OPEN --(failure)-->                OPEN

Use it to wrap calls to flaky downstreams (e.g. a model that's loading
slowly under cold-start). The breaker fast-fails while OPEN, giving the
downstream a chance to recover instead of pummeling it.
"""

from __future__ import annotations

import asyncio
import enum
import threading
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional


class CircuitState(str, enum.Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreakerOpenError(RuntimeError):
    """Raised when the breaker is open and the call is fast-failed."""


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    recovery_seconds: float = 30.0
    name: str = "default"
    _failures: int = 0
    _state: CircuitState = CircuitState.CLOSED
    _opened_at: Optional[float] = None

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._alock = asyncio.Lock()

    # ------------------------------------------------------------------
    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._maybe_half_open()
            return self._state

    @property
    def failures(self) -> int:
        return self._failures

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = CircuitState.CLOSED
            self._opened_at = None

    # ------------------------------------------------------------------
    def _maybe_half_open(self) -> None:
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            if time.monotonic() - self._opened_at >= self.recovery_seconds:
                self._state = CircuitState.HALF_OPEN

    def _record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = CircuitState.CLOSED
            self._opened_at = None

    def _record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if (
                self._state == CircuitState.HALF_OPEN
                or self._failures >= self.failure_threshold
            ):
                self._state = CircuitState.OPEN
                self._opened_at = time.monotonic()

    def _check_open(self) -> None:
        with self._lock:
            self._maybe_half_open()
            if self._state == CircuitState.OPEN:
                raise CircuitBreakerOpenError(f"circuit {self.name!r} is open")

    # ------------------------------------------------------------------
    def call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        self._check_open()
        try:
            result = fn(*args, **kwargs)
        except Exception:
            self._record_failure()
            raise
        self._record_success()
        return result

    async def acall(self, fn: Callable[..., Awaitable[Any]], *args: Any, **kwargs: Any) -> Any:
        self._check_open()
        try:
            result = await fn(*args, **kwargs)
        except Exception:
            self._record_failure()
            raise
        self._record_success()
        return result
