"""Reusable FastAPI dependencies (DB session, current user, request id)."""

from __future__ import annotations

import uuid
from typing import Annotated, Iterator, Optional

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from modelmesh.db.database import get_db
from modelmesh.observability.logging import set_request_id


def db_session() -> Iterator[Session]:
    yield from get_db()


DbSession = Annotated[Session, Depends(db_session)]


def request_id(
    request: Request,
    x_request_id: Optional[str] = Header(default=None, alias="X-Request-Id"),
) -> str:
    rid = x_request_id or getattr(request.state, "request_id", None) or uuid.uuid4().hex
    request.state.request_id = rid
    set_request_id(rid)
    return rid


RequestId = Annotated[str, Depends(request_id)]


def current_user(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> str:
    """Resolve the caller from an API key. In dev, default to ``anonymous``.

    Production deployments should plug in a real lookup against an identity
    store; this stub keeps tests + portfolio demos friction-free.
    """
    if x_api_key is None or x_api_key == "":
        return "anonymous"
    return f"user:{x_api_key[:8]}"


CurrentUser = Annotated[str, Depends(current_user)]
