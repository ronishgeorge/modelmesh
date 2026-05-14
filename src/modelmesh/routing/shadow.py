"""Shadow deployment routing.

The production model always serves the client. A copy of the request is
sent to the shadow model in the background, the responses are compared,
and aggregate stats are kept so we can decide whether to promote the
shadow without ever risking user-facing impact.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional


def _to_vec(x: Any) -> Optional[list[float]]:
    """Best-effort flatten of ``x`` to a list of floats. ``None`` if not numeric."""
    try:
        import numpy as np

        arr = np.asarray(x, dtype=float).ravel()
        return arr.tolist()
    except Exception:
        return None


def cosine_similarity(a: Any, b: Any) -> float:
    va, vb = _to_vec(a), _to_vec(b)
    if va is None or vb is None or len(va) == 0 or len(va) != len(vb):
        return 0.0
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(y * y for y in vb))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def exact_match(a: Any, b: Any) -> bool:
    return a == b


@dataclass
class ShadowReport:
    total: int
    matches: int
    avg_similarity: float

    @property
    def match_rate(self) -> float:
        return self.matches / self.total if self.total else 0.0


class ShadowRouter:
    """Run inference twice — once for the user, once for evaluation."""

    def __init__(self, similarity_threshold: float = 0.99) -> None:
        self.similarity_threshold = float(similarity_threshold)
        self._total = 0
        self._matches = 0
        self._sum_similarity = 0.0
        self._lock = asyncio.Lock()

    async def run(
        self,
        production_call: Callable[[], Awaitable[Any]],
        shadow_call: Callable[[], Awaitable[Any]],
    ) -> Any:
        """Return the production result; fire and compare the shadow."""
        prod_result = await production_call()
        # Fire-and-forget the shadow comparison so we never block users.
        asyncio.create_task(self._compare(prod_result, shadow_call))
        return prod_result

    async def _compare(
        self,
        prod_result: Any,
        shadow_call: Callable[[], Awaitable[Any]],
    ) -> None:
        try:
            shadow_result = await shadow_call()
        except Exception:
            # A failure on the shadow side never affects the user; just record.
            async with self._lock:
                self._total += 1
            return
        sim = cosine_similarity(prod_result, shadow_result)
        match = exact_match(prod_result, shadow_result) or sim >= self.similarity_threshold
        async with self._lock:
            self._total += 1
            self._sum_similarity += sim
            if match:
                self._matches += 1

    def report(self) -> ShadowReport:
        avg = self._sum_similarity / self._total if self._total else 0.0
        return ShadowReport(total=self._total, matches=self._matches, avg_similarity=avg)

    def reset(self) -> None:
        self._total = 0
        self._matches = 0
        self._sum_similarity = 0.0
