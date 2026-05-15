"""SQLAlchemy ORM models for the ModelMesh control plane."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from modelmesh.db.database import Base


class DeploymentType(str, enum.Enum):
    CANARY = "canary"
    SHADOW = "shadow"
    FULL = "full"


class DeploymentStatus(str, enum.Enum):
    ACTIVE = "active"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"
    PROMOTED = "promoted"
    INACTIVE = "inactive"


class Model(Base):
    """A registered model artifact + metadata."""

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_model_name_version"),
        Index("ix_models_name", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    framework: Mapped[str] = mapped_column(String(32), nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(512), nullable=False)
    input_schema: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    output_schema: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    registered_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    extra_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    deployments: Mapped[list["Deployment"]] = relationship(
        "Deployment",
        back_populates="model",
        cascade="all, delete-orphan",
        foreign_keys="Deployment.model_id",
    )

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"<Model name={self.name!r} version={self.version!r} framework={self.framework!r}>"


class Deployment(Base):
    """A live deployment of a specific model version."""

    __tablename__ = "deployments"
    __table_args__ = (
        Index("ix_deployments_model_id", "model_id"),
        Index("ix_deployments_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), nullable=False
    )
    # When the deployment is canary/shadow, this points at the *production* model_id.
    production_model_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), nullable=True
    )
    deployment_type: Mapped[DeploymentType] = mapped_column(
        Enum(DeploymentType, name="deployment_type"),
        nullable=False,
        default=DeploymentType.FULL,
    )
    traffic_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    status: Mapped[DeploymentStatus] = mapped_column(
        Enum(DeploymentStatus, name="deployment_status"),
        nullable=False,
        default=DeploymentStatus.ACTIVE,
    )
    auto_rollback_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    model: Mapped["Model"] = relationship(
        "Model", back_populates="deployments", foreign_keys=[model_id]
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<Deployment id={self.id} type={self.deployment_type.value} "
            f"status={self.status.value} pct={self.traffic_percentage}>"
        )


class Experiment(Base):
    """A/B experiment splitting traffic between two model versions."""

    __tablename__ = "experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    variant_a_model_id: Mapped[int] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), nullable=False
    )
    variant_b_model_id: Mapped[int] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), nullable=False
    )
    split_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    results: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)


class InferenceLog(Base):
    """A single inference call. High write volume — keep columns lean."""

    __tablename__ = "inference_logs"
    __table_args__ = (
        Index("ix_logs_model_ts", "model_name", "timestamp"),
        Index("ix_logs_request_hash", "request_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    variant: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    request_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    response_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
