"""Canary, shadow, and rollback endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from modelmesh.api.dependencies import DbSession
from modelmesh.db.models import (
    Deployment,
    DeploymentStatus,
    DeploymentType,
    Model,
)
from modelmesh.observability.metrics import active_deployments

router = APIRouter(prefix="/deployments", tags=["deployments"])


class DeploymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    model_id: int
    production_model_id: Optional[int] = None
    deployment_type: DeploymentType
    traffic_percentage: float
    status: DeploymentStatus
    auto_rollback_threshold: float
    created_at: datetime
    updated_at: datetime
    notes: Optional[str] = None


class CanaryIn(BaseModel):
    model_name: str = Field(..., min_length=1)
    candidate_version: str = Field(..., min_length=1)
    initial_percentage: float = Field(default=5.0, ge=0.0, le=100.0)
    auto_promote_threshold: float = Field(default=0.1, ge=0.0, le=1.0)
    notes: Optional[str] = None


class ShadowIn(BaseModel):
    model_name: str
    production_version: str
    shadow_version: str
    notes: Optional[str] = None


def _model(db, name: str, version: str) -> Model:
    row = (
        db.execute(
            select(Model).where(Model.name == name, Model.version == version)
        )
        .scalars()
        .first()
    )
    if not row:
        raise HTTPException(404, f"{name}@{version} not found")
    return row


def _refresh_gauges(db) -> None:
    counts: dict[str, int] = {t.value: 0 for t in DeploymentType}
    active = db.execute(
        select(Deployment).where(Deployment.status == DeploymentStatus.ACTIVE)
    ).scalars().all()
    for d in active:
        counts[d.deployment_type.value] = counts.get(d.deployment_type.value, 0) + 1
    for kind, n in counts.items():
        active_deployments.labels(deployment_type=kind).set(n)


@router.get("", response_model=list[DeploymentOut], summary="List all deployments")
def list_deployments(db: DbSession) -> list[Deployment]:
    return list(db.execute(select(Deployment).order_by(Deployment.created_at.desc())).scalars())


@router.post(
    "/canary",
    response_model=DeploymentOut,
    status_code=201,
    summary="Start a canary deployment",
)
def start_canary(payload: CanaryIn, db: DbSession) -> Deployment:
    candidate = _model(db, payload.model_name, payload.candidate_version)
    # Find an active "full" deployment to act as production.
    prod = (
        db.execute(
            select(Deployment)
            .join(Model)
            .where(
                Model.name == payload.model_name,
                Deployment.deployment_type == DeploymentType.FULL,
                Deployment.status == DeploymentStatus.ACTIVE,
            )
            .order_by(Deployment.created_at.desc())
        )
        .scalars()
        .first()
    )
    canary = Deployment(
        model_id=candidate.id,
        production_model_id=prod.model_id if prod else None,
        deployment_type=DeploymentType.CANARY,
        traffic_percentage=payload.initial_percentage,
        status=DeploymentStatus.ACTIVE,
        auto_rollback_threshold=payload.auto_promote_threshold,
        notes=payload.notes,
    )
    db.add(canary)
    db.commit()
    db.refresh(canary)
    _refresh_gauges(db)
    return canary


@router.post(
    "/canary/{deployment_id}/promote",
    response_model=DeploymentOut,
    summary="Promote canary to 100% traffic",
)
def promote_canary(deployment_id: int, db: DbSession) -> Deployment:
    canary = db.get(Deployment, deployment_id)
    if not canary or canary.deployment_type != DeploymentType.CANARY:
        raise HTTPException(404, "canary deployment not found")
    if canary.status != DeploymentStatus.ACTIVE:
        raise HTTPException(409, f"canary is {canary.status.value}, cannot promote")

    # Demote the prior production deployment, if any.
    if canary.production_model_id is not None:
        prior = (
            db.execute(
                select(Deployment).where(
                    Deployment.model_id == canary.production_model_id,
                    Deployment.deployment_type == DeploymentType.FULL,
                    Deployment.status == DeploymentStatus.ACTIVE,
                )
            )
            .scalars()
            .all()
        )
        for d in prior:
            d.status = DeploymentStatus.INACTIVE
    # Create a new full deployment at 100% for the candidate.
    db.add(
        Deployment(
            model_id=canary.model_id,
            deployment_type=DeploymentType.FULL,
            traffic_percentage=100.0,
            status=DeploymentStatus.ACTIVE,
        )
    )
    canary.status = DeploymentStatus.PROMOTED
    canary.traffic_percentage = 100.0
    db.commit()
    db.refresh(canary)
    _refresh_gauges(db)
    return canary


@router.post(
    "/canary/{deployment_id}/rollback",
    response_model=DeploymentOut,
    summary="Roll back a canary immediately",
)
def rollback_canary(deployment_id: int, db: DbSession) -> Deployment:
    canary = db.get(Deployment, deployment_id)
    if not canary or canary.deployment_type != DeploymentType.CANARY:
        raise HTTPException(404, "canary deployment not found")
    if canary.status in (DeploymentStatus.ROLLED_BACK, DeploymentStatus.PROMOTED):
        return canary
    canary.status = DeploymentStatus.ROLLED_BACK
    canary.traffic_percentage = 0.0
    db.commit()
    db.refresh(canary)
    _refresh_gauges(db)
    return canary


@router.post(
    "/shadow",
    response_model=DeploymentOut,
    status_code=201,
    summary="Start a shadow deployment",
)
def start_shadow(payload: ShadowIn, db: DbSession) -> Deployment:
    prod = _model(db, payload.model_name, payload.production_version)
    shadow = _model(db, payload.model_name, payload.shadow_version)
    deployment = Deployment(
        model_id=shadow.id,
        production_model_id=prod.id,
        deployment_type=DeploymentType.SHADOW,
        traffic_percentage=0.0,  # Shadow does not take user-facing traffic.
        status=DeploymentStatus.ACTIVE,
        notes=payload.notes,
    )
    db.add(deployment)
    db.commit()
    db.refresh(deployment)
    _refresh_gauges(db)
    return deployment
