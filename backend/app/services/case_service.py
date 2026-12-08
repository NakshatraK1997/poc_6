"""Business case CRUD (api-design.md section 2)."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.errors import unprocessable
from app.models.orm import Assumption, BenefitItem, BusinessCase, CaseInput, CostItem
from app.models.schemas import CaseCreate, CasePatch
from app.services import scenario_service
from app.services.common import (
    bump, decode_cursor, get_case, lock_case, page, record_event, require_editable, require_revision,
)

INCLUDES = {"inputs": CaseInput, "costs": CostItem, "benefits": BenefitItem, "assumptions": Assumption}
# Includes named in api-design.md whose data does not exist before later stages.
DEFERRED_INCLUDES = {"risks", "analysis", "imports", "approvals"}


def create_case(session: Session, data: CaseCreate, actor: str | None, default_currency: str) -> BusinessCase:
    values = data.model_dump(exclude={"currency"})
    case = BusinessCase(**values, currency=data.currency or default_currency, status="draft", revision=1, created_by=actor, updated_by=actor)
    session.add(case)
    session.flush()
    scenario_service.create_default_scenarios(session, case)
    record_event(session, case, "case.created", actor, "business_case", case.id, after=values | {"currency": case.currency})
    session.commit()
    session.refresh(case)
    return case


def list_cases(session: Session, status: str | None, mode: str | None, q: str | None, limit: int, cursor: str | None):
    offset = decode_cursor(cursor)
    stmt = select(BusinessCase)
    if status:
        stmt = stmt.where(BusinessCase.status == status)
    if mode:
        stmt = stmt.where(BusinessCase.mode == mode)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped.lower()}%"
        stmt = stmt.where(or_(func.lower(BusinessCase.title).like(like, escape="\\"), func.lower(BusinessCase.company_name).like(like, escape="\\")))
    rows = session.execute(stmt.order_by(BusinessCase.updated_at.desc(), BusinessCase.id).offset(offset).limit(limit + 1)).scalars().all()
    return page(list(rows), limit, offset)


def analysis_stale(session: Session, case: BusinessCase) -> bool:
    """True when the current analysis was computed for another revision. False when there is none."""
    rev = session.execute(text("select case_revision from poc6.financial_analyses where case_id = :c and is_current"), {"c": case.id}).scalar()
    return rev is not None and rev != case.revision


def counts(session: Session, case_id: uuid.UUID) -> dict[str, int]:
    out = {name: session.execute(select(func.count()).select_from(model).where(model.case_id == case_id)).scalar_one()
           for name, model in INCLUDES.items()}
    return out


def parse_includes(include: str | None) -> list[str]:
    if not include:
        return []
    names = [p.strip() for p in include.split(",") if p.strip()]
    unsupported = [n for n in names if n in DEFERRED_INCLUDES]
    unknown = [n for n in names if n not in INCLUDES and n not in DEFERRED_INCLUDES and n != "scenarios"]
    if unknown:
        raise unprocessable("include.unknown", f"unknown include: {', '.join(unknown)}", "include")
    if unsupported:
        raise unprocessable("include.not_available", f"include not available until a later stage: {', '.join(unsupported)}", "include")
    return names


def get_detail(session: Session, case_id: uuid.UUID, include: str | None) -> tuple[BusinessCase, dict[str, Any]]:
    names = parse_includes(include)
    case = get_case(session, case_id)
    extra: dict[str, Any] = {"counts": counts(session, case.id)}
    for name in names:
        if name == "scenarios":
            extra["scenarios"] = scenario_service.list_scenarios(session, case.id)
        else:
            model = INCLUDES[name]
            extra[name] = session.execute(select(model).where(model.case_id == case.id).order_by(model.created_at, model.id)).scalars().all()
    return case, extra


def patch_case(session: Session, case_id: uuid.UUID, patch: CasePatch, expected_revision: int, actor: str | None) -> BusinessCase:
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    require_editable(case)
    changes = patch.model_dump(exclude_unset=True, exclude={"expected_revision"})
    for required in ("title", "mode", "horizon_months", "currency"):
        if required in changes and changes[required] is None:
            raise unprocessable("field.required", f"{required} cannot be null", required)
    before = {k: getattr(case, k) for k in changes if getattr(case, k) != changes[k]}
    after = {k: changes[k] for k in before}
    if not before:
        return case  # nothing changed: no revision bump
    for k, v in after.items():
        setattr(case, k, v)
    bump(session, case, actor)
    record_event(session, case, "case.archived" if after.get("status") == "archived" else "case.updated", actor, "business_case", case.id, before, after)
    session.commit()
    session.refresh(case)
    return case


def archive_case(session: Session, case_id: uuid.UUID, expected_revision: int, actor: str | None) -> BusinessCase:
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    if case.status != "archived":
        before = {"status": case.status}
        case.status = "archived"
        bump(session, case, actor)
        record_event(session, case, "case.archived", actor, "business_case", case.id, before, {"status": "archived"})
        session.commit()
    return case


def delete_case(session: Session, case_id: uuid.UUID, expected_revision: int) -> None:
    """Permanent delete; every child row is removed by ON DELETE CASCADE (the audit log goes with it)."""
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    session.delete(case)
    session.commit()
