"""Financial analysis endpoints (api-design.md section 8) and model validation (section 4). Synchronous."""
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.errors import not_found
from app.models.schemas import Revision
from app.routers.deps import Actor, DbSession, IfMatch, optional_revision, set_revision_header
from app.services import analysis_service as an
from app.services.common import get_case, jsonable

router = APIRouter(tags=["analysis"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DriverIn(_Strict):
    driver_type: Literal["benefit_item", "cost_item", "global"]
    parameter: Literal["volume", "value_per_unit", "quantity_saved", "realisation_rate", "amount", "unit_cost", "delay_months"]
    driver_id: uuid.UUID | None = None


class SensitivityIn(_Strict):
    drivers: Annotated[list[DriverIn], Field(max_length=50)] | None = None
    low_rate: Annotated[Decimal, Field(gt=0, le=1, max_digits=9, decimal_places=6)] | None = None
    high_rate: Annotated[Decimal, Field(ge=1, le=5, max_digits=9, decimal_places=6)] | None = None


class AnalysisIn(_Strict):
    sensitivity: SensitivityIn | None = None
    expected_revision: Revision | None = None


class ValidateIn(_Strict):
    scope: Literal["model"] = "model"


@router.post("/business-cases/{case_id}/validate")
def validate(case_id: uuid.UUID, session: DbSession, body: ValidateIn | None = None):
    return jsonable(an.validate_model(session, get_case(session, case_id)))


@router.post("/business-cases/{case_id}/analysis", status_code=201)
def create_analysis(case_id: uuid.UUID, request: Request, session: DbSession, actor: Actor, response: Response, body: AnalysisIn | None = None,
                    if_match: IfMatch = None, idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None):
    body = body or AnalysisIn()
    cache = request.app.state.idempotency
    fp = cache.fingerprint(str(case_id), body.model_dump(mode="json"))
    if (hit := cache.lookup(idempotency_key, fp)) is not None:
        return jsonable(an.analysis_out(session, an.get_analysis(session, hit)))
    cfg = an.parse_sensitivity(body.sensitivity.model_dump(mode="json") if body.sensitivity else None)
    analysis = an.run_analysis(session, case_id, expected_revision=optional_revision(body.expected_revision, if_match), actor=actor, sensitivity=cfg)
    cache.store(idempotency_key, fp, analysis.id)
    set_revision_header(response, analysis.case_revision)
    return jsonable(an.analysis_out(session, analysis))


@router.get("/business-cases/{case_id}/analysis")
def get_current_analysis(case_id: uuid.UUID, session: DbSession):
    get_case(session, case_id)
    a = an.current_analysis(session, case_id)
    if a is None:
        raise not_found("Analysis")
    return jsonable(an.analysis_out(session, a))


@router.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: uuid.UUID, session: DbSession):
    return jsonable(an.analysis_out(session, an.get_analysis(session, analysis_id)))


@router.get("/analyses/{analysis_id}/cashflow")
def get_cashflow(analysis_id: uuid.UUID, session: DbSession, scenario: str = "expected"):
    return jsonable({"items": an.cashflow(session, an.get_analysis(session, analysis_id), scenario)})


@router.get("/analyses/{analysis_id}/sensitivity")
def get_sensitivity(analysis_id: uuid.UUID, session: DbSession):
    out = an.analysis_out(session, an.get_analysis(session, analysis_id))
    return jsonable({"items": out["sensitivity"]})
