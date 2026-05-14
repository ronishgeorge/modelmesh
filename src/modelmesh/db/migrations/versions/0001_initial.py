"""Initial schema: models, deployments, experiments, inference_logs.

Revision ID: 0001_initial
Revises:
Create Date: 2025-01-01 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "models",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("framework", sa.String(32), nullable=False),
        sa.Column("artifact_path", sa.String(512), nullable=False),
        sa.Column("input_schema", sa.JSON, nullable=True),
        sa.Column("output_schema", sa.JSON, nullable=True),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("registered_by", sa.String(128), nullable=True),
        sa.Column("extra_metadata", sa.JSON, nullable=True),
        sa.UniqueConstraint("name", "version", name="uq_model_name_version"),
    )
    op.create_index("ix_models_name", "models", ["name"])

    deployment_type = sa.Enum("canary", "shadow", "full", name="deployment_type")
    deployment_status = sa.Enum(
        "active", "rolling_back", "rolled_back", "promoted", "inactive",
        name="deployment_status",
    )

    op.create_table(
        "deployments",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("production_model_id", sa.Integer, sa.ForeignKey("models.id", ondelete="SET NULL"), nullable=True),
        sa.Column("deployment_type", deployment_type, nullable=False, server_default="full"),
        sa.Column("traffic_percentage", sa.Float, nullable=False, server_default="100.0"),
        sa.Column("status", deployment_status, nullable=False, server_default="active"),
        sa.Column("auto_rollback_threshold", sa.Float, nullable=False, server_default="0.1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("notes", sa.Text, nullable=True),
    )
    op.create_index("ix_deployments_model_id", "deployments", ["model_id"])
    op.create_index("ix_deployments_status", "deployments", ["status"])

    op.create_table(
        "experiments",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("variant_a_model_id", sa.Integer, sa.ForeignKey("models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_b_model_id", sa.Integer, sa.ForeignKey("models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("split_percentage", sa.Float, nullable=False, server_default="50.0"),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("results", sa.JSON, nullable=True),
    )

    op.create_table(
        "inference_logs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("variant", sa.String(32), nullable=True),
        sa.Column("latency_ms", sa.Float, nullable=False),
        sa.Column("status_code", sa.Integer, nullable=False, server_default="200"),
        sa.Column("request_hash", sa.String(64), nullable=True),
        sa.Column("response_hash", sa.String(64), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_logs_model_ts", "inference_logs", ["model_name", "timestamp"])
    op.create_index("ix_logs_request_hash", "inference_logs", ["request_hash"])


def downgrade() -> None:
    op.drop_table("inference_logs")
    op.drop_table("experiments")
    op.drop_table("deployments")
    op.drop_table("models")
    sa.Enum(name="deployment_type").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="deployment_status").drop(op.get_bind(), checkfirst=True)
