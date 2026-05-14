"""Simplified, dependency-free OpenTelemetry-style tracing.

This is a lightweight stand-in for a real OTLP exporter — useful for
correlating events in logs without pulling in the entire OTel SDK. Plug
in a real exporter by replacing ``Span._record``.
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_id: Optional[str] = None
    attributes: Dict[str, Any] = field(default_factory=dict)
    start_ns: int = 0
    end_ns: Optional[int] = None

    @property
    def duration_ms(self) -> float:
        if self.end_ns is None:
            return 0.0
        return (self.end_ns - self.start_ns) / 1_000_000.0

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


_active_trace_id: List[str] = []
_active_parent: List[str] = []
_all_spans: List[Span] = []


@contextmanager
def trace(name: str, **attrs: Any) -> Iterator[Span]:
    """Start a span and yield it. End it on context exit.

    Spans are appended to a process-wide list — replace this with your
    exporter (Jaeger/Tempo/Datadog) in production.
    """
    trace_id = _active_trace_id[-1] if _active_trace_id else uuid.uuid4().hex
    parent_id = _active_parent[-1] if _active_parent else None
    span_id = uuid.uuid4().hex[:16]
    span = Span(
        name=name,
        trace_id=trace_id,
        span_id=span_id,
        parent_id=parent_id,
        attributes=dict(attrs),
        start_ns=time.perf_counter_ns(),
    )
    _active_trace_id.append(trace_id)
    _active_parent.append(span_id)
    try:
        yield span
    finally:
        span.end_ns = time.perf_counter_ns()
        _all_spans.append(span)
        _active_parent.pop()
        _active_trace_id.pop()


def collected_spans() -> List[Span]:
    """Return spans collected so far (mainly for tests)."""
    return list(_all_spans)


def reset_spans() -> None:
    _all_spans.clear()
