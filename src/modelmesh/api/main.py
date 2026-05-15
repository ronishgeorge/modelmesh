"""FastAPI application entry point for ModelMesh."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response

from modelmesh.api.middleware import request_id_middleware
from modelmesh.api.routes import (
    deployments,
    experiments,
    health,
    inference,
    models,
    monitoring,
)
from modelmesh.config import get_settings
from modelmesh.db.database import init_db
from modelmesh.observability.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger("modelmesh.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("modelmesh.startup", env=settings.environment, db=settings.database_url)
    init_db()
    yield
    logger.info("modelmesh.shutdown")


app = FastAPI(
    title="ModelMesh",
    description="Distributed ML model serving platform with canary, shadow, and A/B routing",
    version="0.1.0",
    lifespan=lifespan,
)

app.middleware("http")(request_id_middleware)

# Mount routers
app.include_router(health.router)
app.include_router(models.router)
app.include_router(inference.router)
app.include_router(deployments.router)
app.include_router(experiments.router)
app.include_router(monitoring.router)


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    """Prometheus scrape endpoint."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {
        "service": settings.service_name,
        "version": "0.1.0",
        "docs": "/docs",
        "metrics": "/metrics",
    }
