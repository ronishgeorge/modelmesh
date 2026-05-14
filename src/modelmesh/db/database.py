"""SQLAlchemy engine and session factory.

The engine is lazily created from :mod:`modelmesh.config` and supports
both Postgres (production / docker-compose) and SQLite (tests, local
hacking) without code changes.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from modelmesh.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for every ORM model in the project."""


def _build_engine(database_url: str) -> Engine:
    connect_args = {}
    if database_url.startswith("sqlite"):
        # SQLite + FastAPI threading
        connect_args["check_same_thread"] = False
        return create_engine(database_url, connect_args=connect_args, future=True)
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        future=True,
    )


_settings = get_settings()
engine: Engine = _build_engine(_settings.database_url)
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
    class_=Session,
)


def init_db() -> None:
    """Create all tables. Idempotent. For production use Alembic instead."""
    # Import so SQLAlchemy registers the mappers
    from modelmesh.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db() -> Iterator[Session]:
    """FastAPI dependency that yields a session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager flavor of :func:`get_db` for non-request callers."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
