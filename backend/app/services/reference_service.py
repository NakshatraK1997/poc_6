"""Pricing and benchmark libraries (reference_data) and the deterministic token-cost calculator.

Nothing here ships data: rows are entered by people with a source, assumptions, confidence and a low/expected/high range.
`verification_status` records that a person checked the source; it is set by an unverified caller (shared API key) and is not an approval.
The calculator is plain Decimal arithmetic - the LLM never computes a price (AD-3).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ApiError, conflict, not_found, unprocessable
from app.models import enums as E
from app.models.orm import ReferenceData

LIBRARY_INFO: dict[str, dict[str, str]] = {
    "dev_rate_card": {"agent": "cost_modeller", "title": "Internal development rate cards", "unit_hint": "per day / per hour"},
    "cloud_pricing": {"agent": "cost_modeller", "title": "Cloud infrastructure pricing", "unit_hint": "per month / per hour / per GB"},
    "llm_pricing": {"agent": "cost_modeller", "title": "LLM provider and model token pricing",
                    "unit_hint": "per 1,000,000 input or output tokens (set attributes.token_direction to input or output)"},
    "support_maintenance": {"agent": "cost_modeller", "title": "Support and maintenance costs", "unit_hint": "per month / fraction of build cost per year"},
    "productivity_benchmark": {"agent": "benefit_modeller", "title": "Industry productivity benchmarks", "unit_hint": "fraction / minutes per unit"},
    "time_saving": {"agent": "benefit_modeller", "title": "Time-saving estimates", "unit_hint": "minutes per unit / fraction of time"},
    "error_reduction": {"agent": "benefit_modeller", "title": "Error-reduction benchmarks", "unit_hint": "fraction of errors avoided"},
    "revenue_improvement": {"agent": "benefit_modeller", "title": "Revenue-improvement benchmarks", "unit_hint": "fraction uplift"},
}
MAX_IMPORT_ROWS = 200
_EDITABLE = ("name", "description", "industry", "region", "unit", "currency", "value_low", "value_expected", "value_high", "attributes", "source_name",
             "source_url", "source_reference", "source_date", "assumptions", "confidence", "active")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def out(r: ReferenceData) -> dict[str, Any]:
    cols = ("id", "library", "name", "description", "industry", "region", "unit", "currency", "value_low", "value_expected", "value_high", "attributes",
            "source_name", "source_url", "source_reference", "source_date", "assumptions", "confidence", "verification_status", "verified_by",
            "verified_at", "active", "created_by", "updated_by", "created_at", "updated_at")
    d = {c: getattr(r, c) for c in cols}
    d["agent"] = LIBRARY_INFO[r.library]["agent"]
    d["verified_by_is_unverified_actor"] = True  # the actor is a caller-supplied name, not an authenticated identity
    return d


def _check(values: dict[str, Any]) -> None:
    lo, ex, hi = (values.get(k) for k in ("value_low", "value_expected", "value_high"))
    if None in (lo, ex, hi) or not (lo <= ex <= hi):
        raise unprocessable("range.invalid", "value_low <= value_expected <= value_high is required", "value_expected")
    if values["library"] in E.COST_LIBRARIES and not values.get("currency"):
        raise unprocessable("currency.required", "cost libraries need a currency", "currency")
    if values["library"] == "llm_pricing" and (values.get("attributes") or {}).get("token_direction") not in ("input", "output"):
        raise unprocessable("attributes.token_direction", "llm_pricing rows need attributes.token_direction = input or output", "attributes")


def create(session: Session, data: dict[str, Any], actor: str | None) -> ReferenceData:
    _check(data)
    row = ReferenceData(**data, verification_status="unverified", created_by=actor, updated_by=actor)
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise _integrity(exc) from None
    session.refresh(row)
    return row


def _integrity(exc: IntegrityError) -> ApiError:
    text = str(exc.orig)
    if "ux_reference_data_active_name" in text:
        return conflict("reference.duplicate", "An active entry with this library, name, industry and region already exists; retire it or change the name")
    return unprocessable("reference.invalid", "the entry violates a database rule")


def get(session: Session, rid: uuid.UUID) -> ReferenceData:
    r = session.get(ReferenceData, rid)
    if r is None:
        raise not_found("Reference entry")
    return r


def listing(session: Session, *, library: str | None, industry: str | None, verification: str | None, active: bool | None, q: str | None,
            limit: int, offset: int) -> tuple[list[ReferenceData], int]:
    cond = []
    if library:
        cond.append(ReferenceData.library == library)
    if industry:
        cond.append(func.lower(ReferenceData.industry) == industry.lower())
    if verification:
        cond.append(ReferenceData.verification_status == verification)
    if active is not None:
        cond.append(ReferenceData.active == active)
    if q:
        like = f"%{q.lower()}%"
        cond.append(or_(func.lower(ReferenceData.name).like(like), func.lower(ReferenceData.source_name).like(like)))
    total = session.execute(select(func.count()).select_from(ReferenceData).where(*cond)).scalar_one()
    rows = session.execute(select(ReferenceData).where(*cond).order_by(ReferenceData.library, ReferenceData.name, ReferenceData.id).offset(offset).limit(limit)).scalars().all()
    return list(rows), total


def patch(session: Session, rid: uuid.UUID, changes: dict[str, Any], actor: str | None) -> ReferenceData:
    row = get(session, rid)
    merged = {k: getattr(row, k) for k in _EDITABLE} | {"library": row.library}
    merged.update({k: v for k, v in changes.items() if k in _EDITABLE})
    _check(merged)
    material = {k for k in changes if k not in ("active",) and changes[k] != getattr(row, k)}
    for k in _EDITABLE:
        setattr(row, k, merged[k])
    if material and row.verification_status == "verified":  # a changed value or source must be checked again
        row.verification_status, row.verified_by, row.verified_at = "unverified", None, None
    row.updated_by = actor
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise _integrity(exc) from None
    session.refresh(row)
    return row


def set_verification(session: Session, rid: uuid.UUID, verified: bool, actor: str | None) -> ReferenceData:
    row = get(session, rid)
    if verified:
        if not actor:
            raise unprocessable("actor.required", "X-Actor is required to record who checked the source (the name is not authenticated)", "X-Actor")
        row.verification_status, row.verified_by, row.verified_at = "verified", actor, _now()
    else:
        row.verification_status, row.verified_by, row.verified_at = "unverified", None, None
    row.updated_by = actor
    session.commit()
    session.refresh(row)
    return row


def bulk_create(session: Session, rows: list[dict[str, Any]], actor: str | None) -> list[ReferenceData]:
    """All-or-nothing import. Every row needs a source, assumptions, confidence and a range, exactly like a single create."""
    if not rows or len(rows) > MAX_IMPORT_ROWS:
        raise unprocessable("import.size", f"import between 1 and {MAX_IMPORT_ROWS} rows", "items")
    created = []
    try:
        for i, data in enumerate(rows):
            try:
                _check(data)
            except ApiError as exc:
                raise unprocessable(exc.code, f"row {i + 1}: {exc.message}", f"items[{i}]") from None
            row = ReferenceData(**data, verification_status="unverified", created_by=actor, updated_by=actor)
            session.add(row)
            created.append(row)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise _integrity(exc) from None
    except ApiError:
        session.rollback()
        raise
    for r in created:
        session.refresh(r)
    return created


# ------------------------------------------------------------------ agent view
def agent_entries(session: Session, libraries: tuple[str, ...], industry: str | None, limit: int = 60) -> list[dict[str, Any]]:
    """Active rows for an agent snapshot, matching industry (or industry-agnostic), verified first. Bounded."""
    cond = [ReferenceData.active, ReferenceData.library.in_(libraries)]
    rows = session.execute(select(ReferenceData).where(*cond).order_by(
        (ReferenceData.verification_status == "verified").desc(), ReferenceData.library, ReferenceData.name, ReferenceData.id)).scalars().all()
    ind = (industry or "").strip().lower()
    rows = [r for r in rows if not r.industry or r.industry.strip().lower() == ind]
    return [{"id": str(r.id), "library": r.library, "name": r.name, "unit": r.unit, "currency": r.currency, "industry": r.industry, "region": r.region,
             "value_low": r.value_low, "value_expected": r.value_expected, "value_high": r.value_high, "attributes": r.attributes,
             "source_name": r.source_name, "source_date": r.source_date, "assumptions": r.assumptions, "confidence": r.confidence,
             "verification_status": r.verification_status} for r in rows[:limit]]


# ------------------------------------------------------------------ deterministic calculator
MILLION = Decimal(1_000_000)


def llm_usage_cost(input_tokens: Decimal, output_tokens: Decimal, input_price_per_million: Decimal, output_price_per_million: Decimal,
                   cached_input_tokens: Decimal = Decimal(0), cached_input_price_per_million: Decimal | None = None) -> dict[str, Decimal]:
    """Cost of one request: tokens / 1e6 x price per million tokens. Unrounded results; the cost item stores 4 decimals (unit_cost)."""
    if cached_input_tokens > input_tokens:
        raise unprocessable("tokens.invalid", "cached_input_tokens cannot exceed input_tokens", "cached_input_tokens")
    if cached_input_tokens and cached_input_price_per_million is None:
        raise unprocessable("price.required", "cached_input_price_per_million is required when cached_input_tokens is set", "cached_input_price_per_million")
    fresh = input_tokens - cached_input_tokens
    input_cost = fresh * input_price_per_million / MILLION
    cached_cost = (cached_input_tokens * (cached_input_price_per_million or Decimal(0)) / MILLION)
    output_cost = output_tokens * output_price_per_million / MILLION
    return {"input_cost": input_cost, "cached_input_cost": cached_cost, "output_cost": output_cost, "cost_per_request": input_cost + cached_cost + output_cost}
