"""Prometheus metrics for the API and inference plane.

All metrics live in a dedicated registry so unit tests can reset state
between runs without leaking globals. The default Prometheus collectors
remain on the default registry.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

REGISTRY = CollectorRegistry(auto_describe=True)

# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
http_requests_total = Counter(
    "modelmesh_http_requests_total",
    "Count of HTTP requests by method, path, and status.",
    labelnames=("method", "path", "status"),
    registry=REGISTRY,
)

http_request_duration_seconds = Histogram(
    "modelmesh_http_request_duration_seconds",
    "Latency of HTTP requests in seconds.",
    labelnames=("method", "path"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Predictions
# ---------------------------------------------------------------------------
predictions_total = Counter(
    "modelmesh_predictions_total",
    "Total predictions served, by model and version.",
    labelnames=("model", "version", "status"),
    registry=REGISTRY,
)

prediction_latency = Histogram(
    "modelmesh_prediction_latency_seconds",
    "Per-prediction latency in seconds.",
    labelnames=("model", "version"),
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Deployments + caches
# ---------------------------------------------------------------------------
active_deployments = Gauge(
    "modelmesh_active_deployments",
    "Currently-active deployments, by type.",
    labelnames=("deployment_type",),
    registry=REGISTRY,
)

canary_error_rate = Gauge(
    "modelmesh_canary_error_rate",
    "Sliding-window error rate of canary deployments, in [0, 1].",
    labelnames=("deployment_id",),
    registry=REGISTRY,
)

cache_events = Counter(
    "modelmesh_cache_events_total",
    "Prediction cache events: hit / miss / set / evict.",
    labelnames=("model", "event"),
    registry=REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    """Render the registry to Prometheus exposition format."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
