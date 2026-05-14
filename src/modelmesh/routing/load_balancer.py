"""Power-of-two-choices (P2C) load balancing across model replicas.

P2C picks two replicas at random and routes to whichever has the lower
in-flight count. It avoids the herd behavior of "least-loaded" while
still keeping load close to optimal — see Mitzenmacher (2001).
"""

from __future__ import annotations

import random
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator, List, Optional


@dataclass
class Replica:
    name: str
    in_flight: int = 0
    healthy: bool = True
    # Cumulative requests served — used by callers / metrics.
    served: int = field(default=0)


class P2CLoadBalancer:
    """Stateful P2C balancer. Thread-safe."""

    def __init__(self, replicas: Optional[List[str]] = None) -> None:
        self._replicas: dict[str, Replica] = {}
        self._lock = threading.Lock()
        for r in replicas or []:
            self.add_replica(r)

    def add_replica(self, name: str) -> None:
        with self._lock:
            self._replicas.setdefault(name, Replica(name=name))

    def remove_replica(self, name: str) -> None:
        with self._lock:
            self._replicas.pop(name, None)

    def mark_unhealthy(self, name: str) -> None:
        with self._lock:
            if name in self._replicas:
                self._replicas[name].healthy = False

    def mark_healthy(self, name: str) -> None:
        with self._lock:
            if name in self._replicas:
                self._replicas[name].healthy = True

    @property
    def replicas(self) -> List[Replica]:
        with self._lock:
            return list(self._replicas.values())

    def pick(self) -> Replica:
        with self._lock:
            healthy = [r for r in self._replicas.values() if r.healthy]
            if not healthy:
                raise RuntimeError("No healthy replicas available")
            if len(healthy) == 1:
                return healthy[0]
            a, b = random.sample(healthy, 2)
            return a if a.in_flight <= b.in_flight else b

    @contextmanager
    def lease(self) -> Iterator[Replica]:
        """Acquire a replica for the duration of a request."""
        replica = self.pick()
        with self._lock:
            replica.in_flight += 1
        try:
            yield replica
        finally:
            with self._lock:
                replica.in_flight = max(0, replica.in_flight - 1)
                replica.served += 1
