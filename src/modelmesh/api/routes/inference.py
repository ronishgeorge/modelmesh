"""Inference endpoints with deployment-aware routing."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from modelmesh.api.dependencies import DbSession, RequestId
from modelmesh.db.models import (
    Deployment,
    DeploymentStatus,
    DeploymentType,
    InferenceLog,
    Model,
)
from modelmesh.inference.engine import get_engine
from modelmesh.routing.ab_router import ABRouter

router = APIRouter(tags=["inference"])


class PredictIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    inputs: Any = Field(..., description="JSON-serializable model input(s)")


class PredictOut(BaseModel):
    model_name: str
    version: str
    prediction: Any
    latency_ms: float
    cache_hit: bool
    variant: Optional[str] = None
    request_id: str


def _hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _resolve_active(db, name: str, request_key: str) -> tuple[Model, str]:
    """Pick the (model, variant) to serve for ``name``, honoring deployments."""
    rows = db.execute(select(Model).where(Model.name == name)).scalars().all()
    if not rows:
        raise HTTPException(404, f"model {name!r} not found")
    by_id = {m.id: m for m in rows}

    # Find canary deployments first — they have priority.
    canaries = db.execute(
        select(Deployment).where(
            Deployment.model_id.in_(by_id.keys()),
            Deployment.deployment_type == DeploymentType.CANARY,
            Deployment.status == DeploymentStatus.ACTIVE,
        )
    ).scalars().all()
    for canary in canaries:
        router_ = ABRouter(split_percentage=canary.traffic_percentage)
        if router_.route(request_key) == "B":
            return by_id[canary.model_id], "candidate"
        # Otherwise fall through to production model below.

    # Active "full" deployment is production.
    fulls = db.execute(
        select(Deployment).where(
            Deployment.model_id.in_(by_id.keys()),
            Deployment.deployment_type == DeploymentType.FULL,
            Deployment.status == DeploymentStatus.ACTIVE,
        )
    ).scalars().all()
    if fulls:
        # Pick the most recent full deployment.
        fulls.sort(key=lambda d: d.created_at, reverse=True)
        return by_id[fulls[0].model_id], "production"

    # Fall back to most recent model.
    rows.sort(key=lambda m: m.registered_at, reverse=True)
    return rows[0], "production"


@router.post(
    "/predict/{model_name}",
    response_model=PredictOut,
    summary="Run a single inference",
)
async def predict(
    model_name: str,
    payload: PredictIn,
    request: Request,
    db: DbSession,
    rid: RequestId,
    user_key: Optional[str] = Header(default=None, alias="X-User-Key"),
) -> PredictOut:
    request_key = user_key or rid
    model, variant = _resolve_active(db, model_name, request_key)
    engine = get_engine()
    try:
        result = await engine.predict(
            name=model.name,
            version=model.version,
            framework=model.framework,
            artifact_path=model.artifact_path,
            inputs=payload.inputs,
            variant=variant,
        )
    except Exception as exc:
        db.add(
            InferenceLog(
                model_name=model.name,
                version=model.version,
                variant=variant,
                latency_ms=0.0,
                status_code=500,
                request_hash=_hash(payload.inputs),
            )
        )
        db.commit()
        raise HTTPException(500, f"inference failed: {exc}") from exc

    db.add(
        InferenceLog(
            model_name=model.name,
            version=model.version,
            variant=variant,
            latency_ms=result.latency_ms,
            status_code=200,
            request_hash=_hash(payload.inputs),
            response_hash=_hash(result.prediction),
        )
    )
    db.commit()
    return PredictOut(
        model_name=result.model_name,
        version=result.version,
        prediction=result.prediction,
        latency_ms=result.latency_ms,
        cache_hit=result.cache_hit,
        variant=variant,
        request_id=rid,
    )


class BatchIn(BaseModel):
    inputs: list[Any]


class BatchOut(BaseModel):
    model_name: str
    version: str
    predictions: list[Any]
    latency_ms: float


@router.post(
    "/predict/{model_name}/batch",
    response_model=BatchOut,
    summary="Run a batch of inferences",
)
async def predict_batch(
    model_name: str,
    payload: BatchIn,
    db: DbSession,
    rid: RequestId,
) -> BatchOut:
    if not payload.inputs:
        raise HTTPException(400, "inputs must be a non-empty array")
    model, variant = _resolve_active(db, model_name, rid)
    engine = get_engine()
    result = await engine.predict(
        name=model.name,
        version=model.version,
        framework=model.framework,
        artifact_path=model.artifact_path,
        inputs=payload.inputs,
        variant=variant,
        use_cache=False,
    )
    pred = result.prediction
    if not isinstance(pred, list):
        pred = [pred]
    return BatchOut(
        model_name=result.model_name,
        version=result.version,
        predictions=pred,
        latency_ms=result.latency_ms,
    )
