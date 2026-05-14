"""Liveness, readiness, and metrics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Response
from sqlalchemy import text

from modelmesh import __version__
from modelmesh.api.dependencies import DbSession
from modelmesh.observability.metrics import render_metrics

router = APIRouter(tags=["health"])


@router.get("/health/live", summary="Liveness probe")
def live() -> dict:
    """The process is up. No external dependencies are checked."""
    return {"status": "ok", "version": __version__}


@router.get("/health/ready", summary="Readiness probe")
def ready(db: DbSession) -> dict:
    """Check database connectivity. K8s should gate traffic on this."""
    db.execute(text("SELECT 1"))
    return {"status": "ready", "version": __version__}


@router.get("/metrics", summary="Prometheus metrics")
def metrics() -> Response:
    body, content_type = render_metrics()
    return Response(content=body, media_type=content_type)
