"""Pricing / benchmark libraries and the token-cost calculator. Libraries start empty: nothing is seeded or invented."""
# NOTE: no `from __future__ import annotations`: FastAPI resolves the request models at import time.
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.errors import unprocessable
from app.models import enums as E
from app.models.schemas import Currency, LongText, Name
from app.routers.deps import Actor, DbSession
from app.services import reference_service as svc
from app.services.common import jsonable

router = APIRouter(tags=["reference-data"])
Library = Literal[E.REFERENCE_LIBRARIES]  # type: ignore[valid-type]
Value = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000000"), max_digits=18, decimal_places=6)]
Short200 = Annotated[str, StringConstraints(max_length=200)]
Attributes = Annotated[dict[str, str | int | float | bool | None], Field(max_length=30)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferenceBase(_Strict):
    name: Name
    description: LongText | None = None
    industry: Short200 | None = None
    region: Short200 | None = None
    unit: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    currency: Currency | None = None
    value_low: Value
    value_expected: Value
    value_high: Value
    attributes: Attributes = Field(default_factory=dict)
    source_name: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    source_url: Annotated[str, StringConstraints(max_length=1000)] | None = None
    source_reference: Annotated[str, StringConstraints(max_length=500)] | None = None
    source_date: date | None = None
    assumptions: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    confidence: Literal[E.CONFIDENCES]  # type: ignore[valid-type]


class ReferenceCreate(ReferenceBase):
    library: Library


class ReferencePatch(_Strict):
    name: Name | None = None
    description: LongText | None = None
    industry: Short200 | None = None
    region: Short200 | None = None
    unit: Annotated[str, StringConstraints(min_length=1, max_length=100)] | None = None
    currency: Currency | None = None
    value_low: Value | None = None
    value_expected: Value | None = None
    value_high: Value | None = None
    attributes: Attributes | None = None
    source_name: Annotated[str, StringConstraints(min_length=1, max_length=300)] | None = None
    source_url: Annotated[str, StringConstraints(max_length=1000)] | None = None
    source_reference: Annotated[str, StringConstraints(max_length=500)] | None = None
    source_date: date | None = None
    assumptions: Annotated[str, StringConstraints(min_length=1, max_length=4000)] | None = None
    confidence: Literal[E.CONFIDENCES] | None = None  # type: ignore[valid-type]
    active: bool | None = None


class ReferenceImport(_Strict):
    items: Annotated[list[ReferenceCreate], Field(min_length=1, max_length=svc.MAX_IMPORT_ROWS)]


class VerifyBody(_Strict):
    verified: bool


@router.get("/reference-data/libraries")
def libraries(session: DbSession):
    rows, _ = svc.listing(session, library=None, industry=None, verification=None, active=True, q=None, limit=1000, offset=0)
    counts: dict[str, dict[str, int]] = {}
    for r in rows:
        c = counts.setdefault(r.library, {"active": 0, "verified": 0})
        c["active"] += 1
        c["verified"] += r.verification_status == "verified"
    return {"items": [{"library": k, **v, **counts.get(k, {"active": 0, "verified": 0})} for k, v in svc.LIBRARY_INFO.items()],
            "notice": "Libraries ship empty. Enter values only from a source you can cite; 'verified' means a person checked the source, not that anyone approved it."}


@router.get("/reference-data")
def list_reference(session: DbSession, library: Library | None = None, industry: str | None = None, verification_status: Literal[E.VERIFICATION_STATUSES] | None = None,  # type: ignore[valid-type]
                   active: bool | None = None, q: Annotated[str | None, Query(max_length=100)] = None, limit: Annotated[int, Query(ge=1, le=200)] = 100,
                   offset: Annotated[int, Query(ge=0)] = 0):
    rows, total = svc.listing(session, library=library, industry=industry, verification=verification_status, active=active, q=q, limit=limit, offset=offset)
    return jsonable({"items": [svc.out(r) for r in rows], "total": total})


@router.post("/reference-data", status_code=201)
def create_reference(body: ReferenceCreate, session: DbSession, actor: Actor):
    return jsonable(svc.out(svc.create(session, body.model_dump(), actor)))


@router.post("/reference-data/import", status_code=201)
def import_reference(body: ReferenceImport, session: DbSession, actor: Actor):
    rows = svc.bulk_create(session, [i.model_dump() for i in body.items], actor)
    return jsonable({"created": len(rows), "items": [svc.out(r) for r in rows]})


@router.get("/reference-data/{rid}")
def get_reference(rid: uuid.UUID, session: DbSession):
    return jsonable(svc.out(svc.get(session, rid)))


@router.patch("/reference-data/{rid}")
def patch_reference(rid: uuid.UUID, body: ReferencePatch, session: DbSession, actor: Actor):
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(k, 0) is None for k in ("name", "unit", "source_name", "assumptions", "confidence", "attributes", "active", "value_low", "value_expected", "value_high")):
        raise unprocessable("field.required", "required fields cannot be set to null", "body")
    return jsonable(svc.out(svc.patch(session, rid, changes, actor)))


@router.post("/reference-data/{rid}/verification")
def verify_reference(rid: uuid.UUID, body: VerifyBody, session: DbSession, actor: Actor):
    return jsonable(svc.out(svc.set_verification(session, rid, body.verified, actor)))


# ------------------------------------------------------------------ calculator
Tokens = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000"), max_digits=18, decimal_places=2)]
Price = Annotated[Decimal, Field(ge=0, le=Decimal("1000000"), max_digits=18, decimal_places=6)]


class LlmUsageBody(_Strict):
    input_tokens_per_request: Tokens
    output_tokens_per_request: Tokens
    cached_input_tokens_per_request: Tokens = Decimal(0)
    requests_per_month: Annotated[Decimal, Field(ge=0, le=Decimal("1000000000"), max_digits=18, decimal_places=2)] | None = None
    input_price_per_million: Price | None = None
    output_price_per_million: Price | None = None
    cached_input_price_per_million: Price | None = None
    input_price_reference_id: uuid.UUID | None = None
    output_price_reference_id: uuid.UUID | None = None


@router.post("/calculators/llm-usage")
def llm_usage(body: LlmUsageBody, session: DbSession):
    """Deterministic cost of LLM usage from token counts and a price per million tokens (typed or taken from llm_pricing rows)."""
    prices: dict[str, Decimal | None] = {"input": body.input_price_per_million, "output": body.output_price_per_million}
    used, currency = [], None
    for direction, rid in (("input", body.input_price_reference_id), ("output", body.output_price_reference_id)):
        if rid is None:
            continue
        ref = svc.get(session, rid)
        if ref.library != "llm_pricing" or ref.attributes.get("token_direction") != direction:
            raise unprocessable("reference.mismatch", f"{rid} is not an llm_pricing row with token_direction={direction}", f"{direction}_price_reference_id")
        if ref.unit.lower().replace(",", "").find("million") < 0 and ref.unit.lower().find("1m") < 0:
            raise unprocessable("reference.unit", "the price row must be expressed per 1,000,000 tokens", f"{direction}_price_reference_id")
        prices[direction] = ref.value_expected
        currency = currency or ref.currency
        used.append({"type": "reference", "id": str(ref.id), "label": ref.name, "verification_status": ref.verification_status,
                     "value_low": ref.value_low, "value_expected": ref.value_expected, "value_high": ref.value_high})
    if prices["input"] is None or prices["output"] is None:
        raise unprocessable("price.required", "give input and output prices (typed or from reference rows)", "input_price_per_million")
    c = svc.llm_usage_cost(body.input_tokens_per_request, body.output_tokens_per_request, prices["input"], prices["output"],
                           body.cached_input_tokens_per_request, body.cached_input_price_per_million)
    per_request = c["cost_per_request"]
    warnings = []
    unit_cost = per_request.quantize(Decimal("0.0001"))
    if per_request and abs(unit_cost - per_request) / per_request > Decimal("0.005"):
        warnings.append("Cost per request loses more than 0.5% when stored with 4 decimals; model it per 1,000 requests (use cost_per_1000_requests and the volume in thousands).")
    if any(u["verification_status"] != "verified" for u in used):
        warnings.append("At least one price row is unverified: treat the result as an estimate.")
    monthly = None if body.requests_per_month is None else per_request * body.requests_per_month
    return jsonable({"currency": currency, "cost_per_request": per_request, "cost_per_1000_requests": per_request * 1000, **c,
                     "unit_cost_4dp": unit_cost, "estimated_monthly_cost": monthly, "price_sources": used, "warnings": warnings,
                     "note": "Deterministic Decimal calculation. This is an internal estimate, not a client price commitment."})
