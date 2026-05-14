"""Weighted canary routing with automatic rollback.

A canary deployment sends a small fraction of traffic (e.g. 5%) to a
candidate version. The router maintains a sliding window of outcomes
per variant; if the candidate's error rate crosses the configured
threshold (and we have enough samples), it triggers a rollback.
"""

from __future__ import annotations

import asyncio
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Deque, Literal, Optional

Variant = Literal["production", "candidate"]


@dataclass
class CanaryDecision:
    variant: Variant
    candidate_error_rate: float
    production_error_rate: float
    should_rollback: bool
    samples: int


@dataclass
class _VariantStats:
    outcomes: Deque[bool] = field(default_factory=deque)  # True == error

    def record(self, error: bool, window: int) -> None:
        self.outcomes.append(error)
        while len(self.outcomes) > window:
            self.outcomes.popleft()

    def error_rate(self) -> float:
        if not self.outcomes:
            return 0.0
        return sum(self.outcomes) / len(self.outcomes)

    @property
    def n(self) -> int:
        return len(self.outcomes)


class CanaryRouter:
    """Route between a stable production version and a canary candidate.

    Parameters
    ----------
    traffic_percentage:
        Percentage of traffic to send to the candidate (0–100).
    error_threshold:
        Candidate error rate (0–1) at which we trigger auto-rollback.
    window_size:
        Sliding-window size for the per-variant error rate.
    min_samples:
        Minimum candidate samples before auto-rollback is allowed.
        Prevents tripping on the first few requests.
    rng:
        Optional callable returning a float in ``[0, 1)`` — injectable for
        deterministic tests.
    """

    def __init__(
        self,
        traffic_percentage: float = 5.0,
        error_threshold: float = 0.1,
        window_size: int = 100,
        min_samples: int = 20,
        rng: Optional[Callable[[], float]] = None,
    ) -> None:
        if not 0.0 <= traffic_percentage <= 100.0:
            raise ValueError("traffic_percentage must be in [0, 100]")
        if not 0.0 <= error_threshold <= 1.0:
            raise ValueError("error_threshold must be in [0, 1]")
        self.traffic_percentage = float(traffic_percentage)
        self.error_threshold = float(error_threshold)
        self.window_size = int(window_size)
        self.min_samples = int(min_samples)
        self._rng = rng or random.random
        self._production = _VariantStats()
        self._candidate = _VariantStats()
        self._rolled_back = False
        self._lock = asyncio.Lock()
        self._on_rollback: Optional[Callable[[], Awaitable[None]]] = None

    # ------------------------------------------------------------------
    @property
    def rolled_back(self) -> bool:
        return self._rolled_back

    @property
    def candidate_samples(self) -> int:
        return self._candidate.n

    def set_rollback_hook(self, hook: Callable[[], Awaitable[None]]) -> None:
        """Register an async callback fired exactly once at auto-rollback."""
        self._on_rollback = hook

    # ------------------------------------------------------------------
    def route(self, request_key: Optional[str] = None) -> Variant:
        if self._rolled_back:
            return "production"
        # Use the request key for consistency if provided, else random.
        if request_key is not None:
            from modelmesh.routing.ab_router import ABRouter

            bucket = ABRouter._bucket(request_key)
            return "candidate" if bucket < self.traffic_percentage else "production"
        return "candidate" if self._rng() * 100 < self.traffic_percentage else "production"

    def record(self, variant: Variant, error: bool) -> None:
        if variant == "candidate":
            self._candidate.record(error, self.window_size)
        else:
            self._production.record(error, self.window_size)

    def snapshot(self) -> CanaryDecision:
        cand_err = self._candidate.error_rate()
        should = (
            not self._rolled_back
            and self._candidate.n >= self.min_samples
            and cand_err > self.error_threshold
        )
        return CanaryDecision(
            variant="candidate",
            candidate_error_rate=cand_err,
            production_error_rate=self._production.error_rate(),
            should_rollback=should,
            samples=self._candidate.n,
        )

    async def evaluate(self) -> CanaryDecision:
        """Check current state and trigger rollback if warranted."""
        async with self._lock:
            decision = self.snapshot()
            if decision.should_rollback and not self._rolled_back:
                self._rolled_back = True
                if self._on_rollback is not None:
                    await self._on_rollback()
            return decision

    async def rollback(self) -> None:
        """Force an immediate rollback (idempotent)."""
        async with self._lock:
            if self._rolled_back:
                return
            self._rolled_back = True
            if self._on_rollback is not None:
                await self._on_rollback()

    def reset(self) -> None:
        """Clear sliding windows. Useful for tests."""
        self._production = _VariantStats()
        self._candidate = _VariantStats()
        self._rolled_back = False
