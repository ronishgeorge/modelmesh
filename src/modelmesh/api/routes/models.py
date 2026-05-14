"""Model registry CRUD."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from modelmesh.api.dependencies import CurrentUser, DbSession
from modelmesh.db.models import Deployment, DeploymentStatus, DeploymentType, Model
from modelmesh.registry.store import get_store
from modelmesh.registry.versioning import VersionManager, latest

router = APIRouter(prefix="/models", tags=["models"])


class ModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    version: str
    framework: str
    artifact_path: str
    registered_at: datetime
    registered_by: Optional[str] = None
    input_schema: Optional[dict[str, Any]] = None
    output_schema: Optional[dict[str, Any]] = None
    extra_metadata: Optional[dict[str, Any]] = None


class ModelListOut(BaseModel):
    items: list[ModelOut]
    total: int
    limit: int
    offset: int


class ModelRegisterIn(BaseModel):
    """Pydantic shape of the JSON body used by tests / SDK."""

    name: str = Field(..., min_length=1, max_length=128)
    version: Optional[str] = Field(default=None, max_length=32)
    framework: str = Field(..., min_length=1)
    artifact_path: str = Field(..., min_length=1)
    input_schema: Optional[dict[str, Any]] = None
    output_schema: Optional[dict[str, Any]] = None
    extra_metadata: Optional[dict[str, Any]] = None


@router.post(
    "",
    response_model=ModelOut,
    status_code=201,
    summary="Register a new model version",
)
def register_model_json(
    payload: ModelRegisterIn,
    db: DbSession,
    user: CurrentUser,
) -> Model:
    """JSON registration path. Use this when the artifact is already on disk
    (e.g. mounted volume, S3-synced). The multipart path is upload-based."""
    existing = (
        db.execute(select(Model).where(Model.name == payload.name)).scalars().all()
    )
    if payload.version:
        if any(m.version == payload.version for m in existing):
            raise HTTPException(409, f"version {payload.version!r} already exists for {payload.name!r}")
        version = payload.version
    else:
        version = VersionManager().next_version([m.version for m in existing])

    model = Model(
        name=payload.name,
        version=version,
        framework=payload.framework,
        artifact_path=payload.artifact_path,
        input_schema=payload.input_schema,
        output_schema=payload.output_schema,
        extra_metadata=payload.extra_metadata,
        registered_by=user,
    )
    db.add(model)
    db.flush()

    # Auto-create a 100% deployment if this is the only version.
    has_prod = any(
        d.status == DeploymentStatus.ACTIVE
        for m in existing
        for d in m.deployments
    )
    if not existing or not has_prod:
        db.add(
            Deployment(
                model_id=model.id,
                deployment_type=DeploymentType.FULL,
                traffic_percentage=100.0,
                status=DeploymentStatus.ACTIVE,
            )
        )
    db.commit()
    db.refresh(model)
    return model


@router.post(
    "/upload",
    response_model=ModelOut,
    status_code=201,
    summary="Upload an artifact and register a model in one call",
)
async def register_model_upload(
    db: DbSession,
    user: CurrentUser,
    name: Annotated[str, Form(...)],
    framework: Annotated[str, Form(...)],
    artifact: Annotated[UploadFile, File(...)],
    version: Annotated[Optional[str], Form()] = None,
) -> Model:
    existing = (
        db.execute(select(Model).where(Model.name == name)).scalars().all()
    )
    if version and any(m.version == version for m in existing):
        raise HTTPException(409, f"version {version!r} already exists for {name!r}")
    version = version or VersionManager().next_version([m.version for m in existing])

    store = get_store()
    target_dir = store.model_dir(name, version)
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = (artifact.filename or "model").rsplit(".", 1)[-1]
    target = target_dir / f"model.{suffix}"
    contents = await artifact.read()
    target.write_bytes(contents)

    model = Model(
        name=name,
        version=version,
        framework=framework,
        artifact_path=str(target),
        registered_by=user,
    )
    db.add(model)
    db.commit()
    db.refresh(model)
    return model


@router.get(
    "",
    response_model=ModelListOut,
    summary="List registered models",
)
def list_models(
    db: DbSession,
    framework: Optional[str] = Query(None, description="Filter by framework"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> ModelListOut:
    stmt = select(Model)
    if framework:
        stmt = stmt.where(Model.framework == framework)
    total = len(db.execute(stmt).scalars().all())
    items = (
        db.execute(stmt.order_by(Model.registered_at.desc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return ModelListOut(
        items=[ModelOut.model_validate(m) for m in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{name}", response_model=ModelOut, summary="Get latest version of a model")
def get_model(name: str, db: DbSession) -> Model:
    rows = (
        db.execute(select(Model).where(Model.name == name)).scalars().all()
    )
    if not rows:
        raise HTTPException(404, f"model {name!r} not found")
    latest_version = latest([m.version for m in rows]) or rows[-1].version
    chosen = next(m for m in rows if m.version == latest_version)
    return chosen


@router.get(
    "/{name}/versions",
    response_model=list[ModelOut],
    summary="List all versions of a model (newest first)",
)
def list_versions(name: str, db: DbSession) -> list[Model]:
    rows = (
        db.execute(select(Model).where(Model.name == name).order_by(Model.registered_at.desc()))
        .scalars()
        .all()
    )
    if not rows:
        raise HTTPException(404, f"model {name!r} not found")
    return rows


@router.delete(
    "/{name}/versions/{version}",
    status_code=204,
    summary="Delete a specific version of a model",
)
def delete_version(name: str, version: str, db: DbSession) -> None:
    row = (
        db.execute(
            select(Model).where(Model.name == name, Model.version == version)
        )
        .scalars()
        .first()
    )
    if not row:
        raise HTTPException(404, f"{name}@{version} not found")
    get_store().delete(name, version)
    db.delete(row)
    db.commit()
