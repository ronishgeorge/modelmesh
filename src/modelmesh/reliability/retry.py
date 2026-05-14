"""Retry with exponential backoff + jitter.

Two flavors: a sync decorator (``retry``) and an async helper
(``async_retry``). Backoff doubles every attempt, capped at
``max_backoff_ms``, with a small random jitter to avoid synchronized
retries from many callers.
"""

from __future__ import annotations

import asyncio
import functools
import random
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, Type


@dataclass
class RetryConfig:
    max_attempts: int = 3
    initial_backoff_ms: int = 50
    max_backoff_ms: int = 2_000
    jitter: bool = True
    retry_on: tuple = (Exception,)

    def backoff_seconds(self, attempt: int) -> float:
        base = min(self.initial_backoff_ms * (2 ** (attempt - 1)), self.max_backoff_ms)
        if self.jitter:
            base = base * (0.5 + random.random() / 2)
        return base / 1000.0


def retry(
    max_attempts: int = 3,
    initial_backoff_ms: int = 50,
    max_backoff_ms: int = 2_000,
    retry_on: Iterable[Type[BaseException]] = (Exception,),
) -> Callable:
    """Decorator: retry a sync function with exponential backoff."""
    cfg = RetryConfig(
        max_attempts=max_attempts,
        initial_backoff_ms=initial_backoff_ms,
        max_backoff_ms=max_backoff_ms,
        retry_on=tuple(retry_on),
    )

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            last_exc: BaseException | None = None
            for attempt in range(1, cfg.max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except cfg.retry_on as exc:
                    last_exc = exc
                    if attempt == cfg.max_attempts:
                        break
                    time.sleep(cfg.backoff_seconds(attempt))
            assert last_exc is not None
            raise last_exc

        return wrapper

    return decorator


async def async_retry(
    fn: Callable[..., Awaitable[Any]],
    *args: Any,
    config: RetryConfig | None = None,
    **kwargs: Any,
) -> Any:
    cfg = config or RetryConfig()
    last_exc: BaseException | None = None
    for attempt in range(1, cfg.max_attempts + 1):
        try:
            return await fn(*args, **kwargs)
        except cfg.retry_on as exc:
            last_exc = exc
            if attempt == cfg.max_attempts:
                break
            await asyncio.sleep(cfg.backoff_seconds(attempt))
    assert last_exc is not None
    raise last_exc
