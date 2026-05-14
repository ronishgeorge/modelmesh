"""Stable A/B routing using consistent hashing.

The same ``request_key`` always lands on the same variant, which keeps
per-user experiences consistent across calls.
"""

from __future__ import annotations

import hashlib
from typing import Hashable, Literal

Variant = Literal["A", "B"]


class ABRouter:
    """Consistent-hash router between two variants.

    ``split_percentage`` is the share of traffic that goes to variant **B**
    (the candidate). The remainder goes to variant A (the control).
    """

    def __init__(self, split_percentage: float = 50.0) -> None:
        if not 0.0 <= split_percentage <= 100.0:
            raise ValueError("split_percentage must be in [0, 100]")
        self.split_percentage = float(split_percentage)

    def route(self, request_key: Hashable) -> Variant:
        bucket = self._bucket(request_key)
        return "B" if bucket < self.split_percentage else "A"

    @staticmethod
    def _bucket(key: Hashable) -> float:
        """Map a key to a float in [0, 100) deterministically."""
        h = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
        return (int(h[:8], 16) % 10_000) / 100.0
