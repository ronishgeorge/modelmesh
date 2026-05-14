"""Dynamic micro-batching.

Collects requests for up to ``max_wait_ms`` milliseconds or until
``max_batch_size`` is reached, then invokes the underlying batch
function once and fans the results back out to the original callers.

This is critical for throughput on vectorized ML models — a single
``model.predict`` over 32 rows is dramatically cheaper than 32 separate
calls.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Generic, List, Optional, TypeVar

T = TypeVar("T")
R = TypeVar("R")


@dataclass
class _PendingRequest(Generic[T, R]):
    payload: T
    future: "asyncio.Future[R]"


class DynamicBatcher(Generic[T, R]):
    """Buffer concurrent calls and dispatch them as a single batch.

    Parameters
    ----------
    batch_fn:
        Async function that takes a list of inputs and returns a list of
        outputs of the *same length*.
    max_batch_size:
        Trigger a flush once the buffer reaches this many items.
    max_wait_ms:
        Trigger a flush after this many milliseconds even if the buffer
        is not full.
    """

    def __init__(
        self,
        batch_fn: Callable[[List[T]], Awaitable[List[R]]],
        max_batch_size: int = 32,
        max_wait_ms: int = 10,
    ) -> None:
        if max_batch_size < 1:
            raise ValueError("max_batch_size must be >= 1")
        if max_wait_ms < 0:
            raise ValueError("max_wait_ms must be >= 0")
        self._batch_fn = batch_fn
        self._max_batch_size = max_batch_size
        self._max_wait_ms = max_wait_ms
        self._queue: List[_PendingRequest[T, R]] = []
        self._lock = asyncio.Lock()
        self._flush_task: Optional[asyncio.Task] = None

    async def submit(self, payload: T) -> R:
        loop = asyncio.get_event_loop()
        fut: asyncio.Future[R] = loop.create_future()
        async with self._lock:
            self._queue.append(_PendingRequest(payload=payload, future=fut))
            if len(self._queue) >= self._max_batch_size:
                # Flush immediately on a full batch.
                batch = self._queue
                self._queue = []
                asyncio.create_task(self._flush(batch))
            elif self._flush_task is None or self._flush_task.done():
                self._flush_task = asyncio.create_task(self._timed_flush())
        return await fut

    async def _timed_flush(self) -> None:
        await asyncio.sleep(self._max_wait_ms / 1000.0)
        async with self._lock:
            if not self._queue:
                return
            batch = self._queue
            self._queue = []
        await self._flush(batch)

    async def _flush(self, batch: List[_PendingRequest[T, R]]) -> None:
        if not batch:
            return
        inputs = [req.payload for req in batch]
        try:
            results = await self._batch_fn(inputs)
        except Exception as exc:
            for req in batch:
                if not req.future.done():
                    req.future.set_exception(exc)
            return
        if len(results) != len(batch):
            err = RuntimeError(
                f"batch_fn returned {len(results)} results for {len(batch)} inputs"
            )
            for req in batch:
                if not req.future.done():
                    req.future.set_exception(err)
            return
        for req, res in zip(batch, results):
            if not req.future.done():
                req.future.set_result(res)
