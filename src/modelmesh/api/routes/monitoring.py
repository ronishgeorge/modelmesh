"""Per-model monitoring endpoints (latency, error rate, traffic)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from modelmesh.api.dependencies import DbSession
from modelmesh.db.models import InferenceLog, Model

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


class ModelMetricsOut(BaseModel):
    model_name: str
    window_hours: float
    requests: int
    errors: int
    error_rate: float
    p50_latency_ms: Optional[float]
    p95_latency_ms: Optional[float]
    p99_latency_ms: Optional[float]
    by_variant: dict[str, int]


def _percentile(values: list[float], p: float) -> Optional[float]:
    if not values:
        return None
    values = sorted(values)
    k = max(0, min(len(values) - 1, int(round((p / 100.0) * (len(values) - 1)))))
    return float(values[k])


@router.get("/{model_name}", response_model=ModelMetricsOut, summary="Per-model metrics")
def model_metrics(
    model_name: str,
    db: DbSession,
    window_hours: float = Query(1.0, gt=0, le=168),
) -> ModelMetricsOut:
    exists = db.execute(select(Model).where(Model.name == model_name)).scalars().first()
    if not exists:
        raise HTTPException(404, f"model {model_name!r} not found")
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    rows = (
        db.execute(
            select(InferenceLog).where(
                InferenceLog.model_name == model_name,
                InferenceLog.timestamp >= cutoff,
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return ModelMetricsOut(
            model_name=model_name,
            window_hours=window_hours,
            requests=0,
            errors=0,
            error_rate=0.0,
            p50_latency_ms=None,
            p95_latency_ms=None,
            p99_latency_ms=None,
            by_variant={},
        )
    latencies = [r.latency_ms for r in rows]
    errors = sum(1 for r in rows if r.status_code >= 400)
    by_variant: dict[str, int] = {}
    for r in rows:
        v = r.variant or "production"
        by_variant[v] = by_variant.get(v, 0) + 1
    return ModelMetricsOut(
        model_name=model_name,
        window_hours=window_hours,
        requests=len(rows),
        errors=errors,
        error_rate=errors / len(rows),
        p50_latency_ms=_percentile(latencies, 50),
        p95_latency_ms=_percentile(latencies, 95),
        p99_latency_ms=_percentile(latencies, 99),
        by_variant=by_variant,
    )


class TrafficRow(BaseModel):
    model_name: str
    version: str
    requests: int


@router.get(
    "/traffic/summary",
    response_model=list[TrafficRow],
    summary="Recent traffic per model+version",
)
def traffic_summary(
    db: DbSession,
    window_hours: float = Query(1.0, gt=0, le=168),
) -> list[TrafficRow]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    stmt = (
        select(
            InferenceLog.model_name,
            InferenceLog.version,
            func.count(InferenceLog.id).label("n"),
        )
        .where(InferenceLog.timestamp >= cutoff)
        .group_by(InferenceLog.model_name, InferenceLog.version)
    )
    rows = db.execute(stmt).all()
    return [TrafficRow(model_name=r[0], version=r[1], requests=r[2]) for r in rows]
