"""A/B experiment config."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from modelmesh.api.dependencies import DbSession
from modelmesh.db.models import Experiment, Model

router = APIRouter(prefix="/experiments", tags=["experiments"])


class ExperimentIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    model_name: str
    variant_a_version: str
    variant_b_version: str
    split_percentage: float = Field(default=50.0, ge=0, le=100)


class ExperimentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    variant_a_model_id: int
    variant_b_model_id: int
    split_percentage: float
    started_at: datetime
    ended_at: Optional[datetime] = None
    results: Optional[dict[str, Any]] = None


def _resolve(db, name: str, version: str) -> Model:
    m = (
        db.execute(select(Model).where(Model.name == name, Model.version == version))
        .scalars()
        .first()
    )
    if not m:
        raise HTTPException(404, f"{name}@{version} not found")
    return m


@router.post(
    "",
    response_model=ExperimentOut,
    status_code=201,
    summary="Create an A/B experiment",
)
def create_experiment(payload: ExperimentIn, db: DbSession) -> Experiment:
    a = _resolve(db, payload.model_name, payload.variant_a_version)
    b = _resolve(db, payload.model_name, payload.variant_b_version)
    exp = Experiment(
        name=payload.name,
        variant_a_model_id=a.id,
        variant_b_model_id=b.id,
        split_percentage=payload.split_percentage,
    )
    db.add(exp)
    db.commit()
    db.refresh(exp)
    return exp


@router.get(
    "",
    response_model=list[ExperimentOut],
    summary="List experiments",
)
def list_experiments(db: DbSession) -> list[Experiment]:
    return list(db.execute(select(Experiment).order_by(Experiment.started_at.desc())).scalars())


@router.post(
    "/{experiment_id}/end",
    response_model=ExperimentOut,
    summary="End an experiment",
)
def end_experiment(experiment_id: int, db: DbSession, results: Optional[dict[str, Any]] = None) -> Experiment:
    exp = db.get(Experiment, experiment_id)
    if not exp:
        raise HTTPException(404, "experiment not found")
    exp.ended_at = datetime.now(timezone.utc)
    if results:
        exp.results = results
    db.commit()
    db.refresh(exp)
    return exp
