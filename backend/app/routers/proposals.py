"""Risks and scenarios: list, read and review (accept / reject) proposals (api-design.md sections 3 and 7, review part only)."""
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from app.errors import not_found
from app.models import enums as E
from app.models.orm import Risk, Scenario
from app.models.schemas import ReviewBody
from app.routers.deps import Actor, DbSession, IfMatch, set_revision_header
from app.services import proposal_service as ps
from app.services.common import decode_cursor, get_case, jsonable, page, resolve_revision

router = APIRouter(tags=["risks", "scenarios"])
StatusFilter = Literal[E.STATUSES]  # type: ignore[valid-type]

_PROV = ("source_type", "status", "import_item_id", "agent_run_id", "source_refs", "user_edited", "created_at", "updated_at")


def _risk(r: Risk) -> dict:
    return jsonable({"id": r.id, "case_id": r.case_id, "title": r.title, "description": r.description, "category": r.category,
                     "likelihood": r.likelihood, "impact": r.impact, "affected_driver_refs": r.affected_driver_refs,
                     "mitigation": r.mitigation, "owner": r.owner, **{f: getattr(r, f) for f in _PROV}})


def _scenario(session, s: Scenario) -> dict:
    adj = [{"id": a.id, "target_type": a.target_type, "target_id": a.target_id, "target_key": a.target_key, "parameter": a.parameter,
            "value": a.value, "rationale": a.rationale, "source_refs": a.source_refs} for a in ps.adjustments_of(session, s.id)]
    return jsonable({"id": s.id, "case_id": s.case_id, "kind": s.kind, "name": s.name, "description": s.description, "rationale": s.rationale,
                     **{f: getattr(s, f) for f in _PROV}, "adjustments": adj})


def _make(model, path: str, render):
    @router.get(f"/business-cases/{{case_id}}/{path}", name=f"list_{path}")
    def list_(case_id: uuid.UUID, session: DbSession, status: StatusFilter | None = None,
              limit: Annotated[int, Query(ge=1, le=200)] = 50, cursor: str | None = None):
        get_case(session, case_id)
        offset = decode_cursor(cursor)
        items, nxt = page(list(ps.list_rows(session, model, case_id, status, limit, offset)), limit, offset)
        return {"items": [render(session, r) for r in items], "next_cursor": nxt}

    @router.post(f"/business-cases/{{case_id}}/{path}/review", name=f"review_{path}")
    def review(case_id: uuid.UUID, payload: ReviewBody, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):
        expected = resolve_revision(payload.expected_revision, if_match)
        rows, revision = ps.review(session, model, case_id, [d.model_dump() for d in payload.decisions], expected_revision=expected, actor=actor)
        set_revision_header(response, revision)
        return {"items": [render(session, r) for r in rows], "revision": revision}

    @router.get(f"/business-cases/{{case_id}}/{path}/{{item_id}}", name=f"get_{path}")
    def get_(case_id: uuid.UUID, item_id: uuid.UUID, session: DbSession):
        get_case(session, case_id)
        row = session.get(model, item_id)
        if row is None or row.case_id != case_id:
            raise not_found(model.__tablename__.rstrip("s").capitalize())
        return render(session, row)


_make(Risk, "risks", lambda s, r: _risk(r))
_make(Scenario, "scenarios", _scenario)
