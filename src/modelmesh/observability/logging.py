"""Structured JSON logging.

Uses :mod:`structlog` if available (it is, via requirements.txt) so logs
carry request IDs, model names, latencies, etc. in a key-value form that
Loki / CloudWatch / Datadog can parse natively.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from typing import Any

from modelmesh.config import get_settings

_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def set_request_id(request_id: str) -> None:
    _request_id_ctx.set(request_id)


def get_request_id() -> str:
    return _request_id_ctx.get()


def configure_logging(level: str | None = None) -> None:
    """Configure stdlib + structlog. Safe to call multiple times."""
    settings = get_settings()
    log_level = (level or settings.log_level).upper()
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
        force=True,
    )
    try:
        import structlog

        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True),
                _inject_request_id,
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(
                getattr(logging, log_level, logging.INFO)
            ),
            context_class=dict,
            logger_factory=structlog.PrintLoggerFactory(),
            cache_logger_on_first_use=True,
        )
    except ImportError:  # pragma: no cover - structlog is a hard dep
        pass


def _inject_request_id(logger: Any, method_name: str, event_dict: dict) -> dict:
    event_dict.setdefault("request_id", get_request_id())
    event_dict.setdefault("service", get_settings().service_name)
    return event_dict


def get_logger(name: str = "modelmesh") -> Any:
    try:
        import structlog

        return structlog.get_logger(name)
    except ImportError:  # pragma: no cover
        return logging.getLogger(name)
