"""Chaos engineering utilities.

A ``ChaosMonkey`` can be configured with a *failure rate* and/or
*latency injection*. Wrap a call site and it will probabilistically
raise or sleep — useful for verifying the canary auto-rollback path
without needing an actual broken model.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable


class InjectedFailure(RuntimeError):
    """Raised by the ChaosMonkey when it fails a request on purpose."""


@dataclass
class ChaosMonkey:
    failure_rate: float = 0.0
    latency_ms: int = 0
    enabled: bool = True
    seed: int | None = None

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def _should_fail(self) -> bool:
        return self.enabled and self.failure_rate > 0 and self._rng.random() < self.failure_rate

    def maybe_inject(self) -> None:
        """Synchronous variant: sleeps + maybe raises."""
        if not self.enabled:
            return
        if self.latency_ms > 0:
            time.sleep(self.latency_ms / 1000.0)
        if self._should_fail():
            raise InjectedFailure("chaos: injected failure")

    async def maybe_inject_async(self) -> None:
        if not self.enabled:
            return
        if self.latency_ms > 0:
            await asyncio.sleep(self.latency_ms / 1000.0)
        if self._should_fail():
            raise InjectedFailure("chaos: injected failure")

    def wrap(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            self.maybe_inject()
            return fn(*args, **kwargs)

        return wrapped

    def wrap_async(self, fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            await self.maybe_inject_async()
            return await fn(*args, **kwargs)

        return wrapped
