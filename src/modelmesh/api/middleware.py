"""HTTP middleware: request IDs, latency tracking, error handling."""

from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from modelmesh.observability.logging import get_logger, set_request_id
from modelmesh.observability.metrics import (
    http_request_duration_seconds,
    http_requests_total,
)

logger = get_logger("modelmesh.middleware")


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
    request.state.request_id = rid
    set_request_id(rid)
    response = await call_next(request)
    response.headers["X-Request-Id"] = rid
    return response


async def latency_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    start = time.perf_counter()
    path = request.scope.get("route").path if request.scope.get("route") else request.url.path
    try:
        response = await call_next(request)
        status = response.status_code
    except Exception:
        elapsed = time.perf_counter() - start
        http_requests_total.labels(method=request.method, path=path, status="500").inc()
        http_request_duration_seconds.labels(method=request.method, path=path).observe(elapsed)
        raise
    elapsed = time.perf_counter() - start
    http_requests_total.labels(method=request.method, path=path, status=str(status)).inc()
    http_request_duration_seconds.labels(method=request.method, path=path).observe(elapsed)
    response.headers["X-Response-Time-Ms"] = f"{elapsed * 1000:.2f}"
    return response


async def error_handler(request: Request, exc: Exception) -> Response:
    """Catch-all error handler producing a consistent error envelope."""
    logger.error("unhandled_exception", error=str(exc), path=str(request.url))
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "type": exc.__class__.__name__,
                "message": str(exc),
                "request_id": getattr(request.state, "request_id", None),
            }
        },
    )


def register_middleware(app: FastAPI) -> None:
    app.middleware("http")(request_id_middleware)
    app.middleware("http")(latency_middleware)
    app.add_exception_handler(Exception, error_handler)
