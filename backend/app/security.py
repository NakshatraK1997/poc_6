"""Phase 1 access model (system-architecture.md section 9, AD-10).

* Every /api/* route except GET /api/health needs X-API-Key equal to the API_KEY setting (constant-time compare).
* This is a shared deployment secret for a trusted network. It is NOT user authentication.
* The actor (X-Actor header) is free text supplied by the caller. It is stored and always labelled
  unverified: anyone holding the API key can claim any name.
"""
from __future__ import annotations

import re
import secrets

from fastapi import Header, Request

from app.errors import ApiError, unprocessable

ACTOR_VERIFIED = False  # explicit: identity is never verified in Phase 1
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    expected = request.app.state.settings.api_key.encode("utf-8")
    supplied = (x_api_key or "").encode("utf-8")
    if not x_api_key or not secrets.compare_digest(supplied, expected):
        raise ApiError(401, "unauthorized", "Missing or invalid API key")


def get_actor(x_actor: str | None = Header(default=None)) -> str | None:
    """Unverified caller-supplied name, stored as text (max 200 characters, no control characters)."""
    if x_actor is None:
        return None
    actor = x_actor.strip()
    if not actor:
        return None
    if len(actor) > 200 or _CONTROL.search(actor):
        raise unprocessable("value.invalid", "X-Actor must be at most 200 characters without control characters", "X-Actor")
    return actor
