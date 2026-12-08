import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response

from app.models import enums as E
from app.models.schemas import CaseCreate, CaseOut, CasePatch, CaseSummary
from app.routers.deps import Actor, DbSession, ExpectedRevisionQuery, IfMatch, set_revision_header
from app.services import case_service
from app.services.common import resolve_revision

router = APIRouter(prefix="/business-cases", tags=["business cases"])

CaseStatus = Literal[E.CASE_STATUSES]  # type: ignore[valid-type]
CaseMode = Literal[E.CASE_MODES]  # type: ignore[valid-type]


def _case_out(session, case) -> CaseOut:
    out = CaseOut.model_validate(case)
    out.analysis_stale = case_service.analysis_stale(session, case)
    return out


@router.post("", status_code=201, response_model=CaseOut)
def create_case(body: CaseCreate, request: Request, session: DbSession, actor: Actor, response: Response):
    case = case_service.create_case(session, body, actor, request.app.state.settings.default_currency)
    set_revision_header(response, case.revision)
    response.headers["Location"] = f"/api/business-cases/{case.id}"
    return _case_out(session, case)


@router.get("")
def list_cases(session: DbSession, status: CaseStatus | None = None, mode: CaseMode | None = None,
               q: Annotated[str | None, Query(max_length=200)] = None,
               limit: Annotated[int, Query(ge=1, le=200)] = 50, cursor: str | None = None):
    rows, next_cursor = case_service.list_cases(session, status, mode, q, limit, cursor)
    return {"items": [CaseSummary.model_validate(r) for r in rows], "next_cursor": next_cursor}


@router.get("/{case_id}")
def get_case(case_id: uuid.UUID, session: DbSession, include: str | None = None):
    """Default: case fields + counts. `?include=inputs,costs,benefits,assumptions,scenarios` adds those collections."""
    from app.models import schemas as s

    case, extra = case_service.get_detail(session, case_id, include)
    out = _case_out(session, case).model_dump(mode="json")
    out["counts"] = extra["counts"]
    mapping = {"inputs": s.InputOut, "costs": s.CostItemOut, "benefits": s.BenefitItemOut, "assumptions": s.AssumptionOut}
    for name, model in mapping.items():
        if name in extra:
            out[name] = [model.model_validate(r).model_dump(mode="json") for r in extra[name]]
    if "scenarios" in extra:
        out["scenarios"] = [
            {**s.ScenarioOut.model_validate(x["scenario"]).model_dump(mode="json", exclude={"adjustments"}),
             "adjustments": [s.ScenarioAdjustmentOut.model_validate(a).model_dump(mode="json") for a in x["adjustments"]]}
            for x in extra["scenarios"]]
    return out


@router.patch("/{case_id}", response_model=CaseOut)
def patch_case(case_id: uuid.UUID, body: CasePatch, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):
    expected = resolve_revision(body.expected_revision, if_match)
    case = case_service.patch_case(session, case_id, body, expected, actor)
    set_revision_header(response, case.revision)
    return _case_out(session, case)


@router.delete("/{case_id}", status_code=204)
def delete_case(case_id: uuid.UUID, session: DbSession, actor: Actor, hard: bool = False, expected_revision: ExpectedRevisionQuery = None,
                if_match: IfMatch = None):
    """Archives the case. `?hard=true` deletes it permanently (cascade). Send expected_revision (query) or If-Match."""
    expected = resolve_revision(None, if_match, expected_revision)
    if hard:
        case_service.delete_case(session, case_id, expected)
        return Response(status_code=204)
    case = case_service.archive_case(session, case_id, expected, actor)
    return Response(status_code=204, headers={"X-Case-Revision": str(case.revision)})
