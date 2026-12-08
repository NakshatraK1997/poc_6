"""Helpers shared by the services: revision handling, case lock, audit events, pagination, JSON conversion."""
from __future__ import annotations

import base64
import json
import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError, conflict, not_found, unprocessable
from app.models.orm import BusinessCase, CaseEvent
from app.security import ACTOR_VERIFIED

_IF_MATCH = re.compile(r'^\s*(?:W/)?"?(\d+)"?\s*$')


def resolve_revision(body_value: int | None, if_match: str | None, query_value: int | None = None) -> int:
    """expected_revision from the body (or query) or the If-Match header; one of them is required (FR-3)."""
    candidates: list[int] = [v for v in (body_value, query_value) if v is not None]
    if if_match is not None:
        match = _IF_MATCH.match(if_match)
        if not match:
            raise unprocessable("revision.invalid", "If-Match must be the case revision number", "If-Match")
        candidates.append(int(match.group(1)))
    if not candidates:
        raise unprocessable("revision.required", "expected_revision (body or query) or the If-Match header is required", "expected_revision")
    if len(set(candidates)) > 1:
        raise unprocessable("revision.ambiguous", "expected_revision and If-Match disagree", "expected_revision")
    return candidates[0]


def lock_case(session: Session, case_id: uuid.UUID) -> BusinessCase:
    """Row lock: concurrent writers of one case are serialised, so revision checks cannot interleave."""
    case = session.execute(select(BusinessCase).where(BusinessCase.id == case_id).with_for_update()).scalar_one_or_none()
    if case is None:
        raise not_found("Business case")
    return case


def get_case(session: Session, case_id: uuid.UUID) -> BusinessCase:
    case = session.get(BusinessCase, case_id)
    if case is None:
        raise not_found("Business case")
    return case


def require_revision(case: BusinessCase, expected: int) -> None:
    if case.revision != expected:
        raise ApiError(409, "revision_conflict", "The case was changed by someone else; reload and retry", current_revision=case.revision)


def require_editable(case: BusinessCase) -> None:
    if case.status == "archived":
        raise conflict("case_archived", "The case is archived and cannot be changed")
    if case.status in ("in_review", "approved"):
        raise conflict("case_locked", f"The case is {case.status}; editing it requires the reopen workflow (approvals stage)")


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (uuid.UUID, datetime)):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def bump(session: Session, case: BusinessCase, actor: str | None) -> int:
    """Every mutation of a case or its child rows increments the revision (database-design.md 2.1)."""
    case.revision += 1
    case.updated_by = actor
    session.flush()
    return case.revision


def record_event(session: Session, case: BusinessCase, event_type: str, actor: str | None,
                 entity_type: str | None = None, entity_id: uuid.UUID | None = None,
                 before: dict | None = None, after: dict | None = None) -> None:
    """Append-only audit entry. The actor is caller-supplied text and is always recorded as unverified."""
    diff: dict[str, Any] = {"actor_verified": ACTOR_VERIFIED}
    if before is not None:
        diff["before"] = jsonable(before)
    if after is not None:
        diff["after"] = jsonable(after)
    session.add(CaseEvent(case_id=case.id, revision=case.revision, event_type=event_type, entity_type=entity_type,
                          entity_id=entity_id, actor=actor, diff=diff))


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        offset = int(json.loads(base64.urlsafe_b64decode(padded.encode()))["o"])
        if offset < 0:
            raise ValueError
        return offset
    except Exception:  # noqa: BLE001 - any malformed cursor is a client error
        raise unprocessable("cursor.invalid", "cursor is not valid", "cursor") from None


def page(rows: list, limit: int, offset: int) -> tuple[list, str | None]:
    """rows were fetched with limit + 1."""
    more = len(rows) > limit
    return rows[:limit], encode_cursor(offset + limit) if more else None
