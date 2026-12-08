"""Generic service for the four case-content collections: inputs, cost-items, benefit-items, assumptions.

Every write: locks the case row, checks expected_revision, refuses archived/locked cases, validates the complete row
(field limits + cross-field rules + same-case references), writes, increments the case revision once and appends an audit event.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ApiError, api_error_from_validation, conflict, not_found, unprocessable
from app.models import schemas
from app.models.orm import Assumption, BenefitItem, BusinessCase, CaseInput, CostItem
from app.models.rules import RULES
from app.services import integrity
from app.services.common import (
    bump, decode_cursor, get_case, lock_case, page, record_event, require_editable, require_revision,
)


@dataclass(frozen=True)
class Kind:
    path: str
    entity_type: str
    label: str
    model: type
    out: type
    max_count: int  # per case (financial-model.md 9.3)

    @property
    def body(self) -> type:
        return schemas.BODIES[self.path]

    @property
    def fields(self) -> list[str]:
        return list(self.body.model_fields)


KINDS: dict[str, Kind] = {
    "inputs": Kind("inputs", "case_input", "Input", CaseInput, schemas.InputOut, 500),
    "cost-items": Kind("cost-items", "cost_item", "Cost item", CostItem, schemas.CostItemOut, 200),
    "benefit-items": Kind("benefit-items", "benefit_item", "Benefit item", BenefitItem, schemas.BenefitItemOut, 200),
    "assumptions": Kind("assumptions", "assumption", "Assumption", Assumption, schemas.AssumptionOut, 100),
}


# ------------------------------------------------------------------ helpers
def validate_row(kind: Kind, data: dict[str, Any], status: str, prefix: str = "") -> dict[str, Any]:
    """Return the validated column values for a row, or raise a 422 ApiError listing every issue found."""
    try:
        body = kind.body.model_validate(data)
    except ValidationError as exc:
        raise api_error_from_validation(exc, prefix) from None
    values = {f: getattr(body, f) for f in kind.fields}
    values["source_refs"] = [r.model_dump(exclude_none=True) for r in body.source_refs]  # type: ignore[attr-defined]
    issues = RULES[kind.path](values, status)
    if issues:
        issues = [{**i, "path": f"{prefix}{i['path']}"} for i in issues]
        single = len(issues) == 1
        raise ApiError(422, issues[0]["code"] if single else "validation_failed",
                       issues[0]["message"] if single else f"{len(issues)} validation errors", issues)
    return values


def _current(kind: Kind, row: Any) -> dict[str, Any]:
    return {f: getattr(row, f) for f in kind.fields}


def _find(session: Session, kind: Kind, case_id: uuid.UUID, item_id: uuid.UUID):
    row = session.execute(select(kind.model).where(kind.model.id == item_id, kind.model.case_id == case_id)).scalar_one_or_none()
    if row is None:
        raise not_found(kind.label)
    return row


def _count(session: Session, kind: Kind, case_id: uuid.UUID) -> int:
    return session.execute(select(func.count()).select_from(kind.model).where(kind.model.case_id == case_id)).scalar_one()


def _flush(session: Session, kind: Kind) -> None:
    """Translate a database constraint hit (which the validation above should have caught) into an API error."""
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or "constraint"
        if name == "ux_case_inputs_case_key":
            raise conflict("input.duplicate_key", "An input with this key already exists in the case (rejected inputs are ignored)") from None
        raise unprocessable("constraint_violation", f"{kind.label} violates database constraint {name}") from None


def _out(kind: Kind, row: Any, revision: int | None = None):
    """Serialise a row as stored (after commit the row is refreshed so Decimal scale and timestamps match the database)."""
    out = kind.out.model_validate(row)
    out.revision = revision  # type: ignore[attr-defined]
    return out


def _changed(kind: Kind, row: Any, values: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    return {f: (getattr(row, f), values[f]) for f in kind.fields if getattr(row, f) != values[f]}


def _mutation_context(session: Session, case_id: uuid.UUID, expected_revision: int) -> BusinessCase:
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    require_editable(case)
    return case


# ------------------------------------------------------------------ reads
def list_items(session: Session, kind: Kind, case_id: uuid.UUID, status: str | None, source_type: str | None, limit: int, cursor: str | None):
    get_case(session, case_id)
    offset = decode_cursor(cursor)
    stmt = select(kind.model).where(kind.model.case_id == case_id)
    if status:
        stmt = stmt.where(kind.model.status == status)
    if source_type:
        stmt = stmt.where(kind.model.source_type == source_type)
    rows = session.execute(stmt.order_by(kind.model.created_at, kind.model.id).offset(offset).limit(limit + 1)).scalars().all()
    items, nxt = page(list(rows), limit, offset)
    return [_out(kind, r) for r in items], nxt


def get_item(session: Session, kind: Kind, case_id: uuid.UUID, item_id: uuid.UUID):
    get_case(session, case_id)
    return _out(kind, _find(session, kind, case_id, item_id))


# ------------------------------------------------------------------ writes
def create_item(session: Session, kind: Kind, case_id: uuid.UUID, data: dict[str, Any], *, expected_revision: int, actor: str | None,
                source_type: str = "user", status: str = "accepted", import_item_id: uuid.UUID | None = None,
                agent_run_id: uuid.UUID | None = None):
    """The HTTP API always creates source_type=user, status=accepted. Other callers (import apply, agent apply in later stages)
    pass their own provenance; the same-case checks below apply to them too."""
    case = _mutation_context(session, case_id, expected_revision)
    values = validate_row(kind, data, status)
    if _count(session, kind, case_id) >= kind.max_count:
        raise unprocessable("limit.exceeded", f"at most {kind.max_count} {kind.path} per case", kind.path)
    integrity.check_row(session, case_id, kind.path, values, agent_run_id=agent_run_id, import_item_id=import_item_id)
    row = kind.model(case_id=case_id, **values, source_type=source_type, status=status, import_item_id=import_item_id,
                     agent_run_id=agent_run_id, user_edited=False)
    session.add(row)
    _flush(session, kind)
    bump(session, case, actor)
    record_event(session, case, "item.created", actor, kind.entity_type, row.id, after=values)
    session.commit()
    session.refresh(row)
    return _out(kind, row, case.revision)


def patch_item(session: Session, kind: Kind, case_id: uuid.UUID, item_id: uuid.UUID, patch: dict[str, Any], *,
               expected_revision: int, actor: str | None):
    """`patch` holds only the fields the caller sent (exclude_unset). The merged row is validated as a whole."""
    case = _mutation_context(session, case_id, expected_revision)
    row = _find(session, kind, case_id, item_id)
    new_status = patch.pop("status", None) or row.status
    values = validate_row(kind, _current(kind, row) | patch, new_status)
    changed = _changed(kind, row, values)
    if not changed and new_status == row.status:
        return _out(kind, row, case.revision)  # nothing to do: no revision bump
    integrity.check_row(session, case_id, kind.path, values)
    before = {f: old for f, (old, _) in changed.items()}
    after = {f: values[f] for f in changed}
    for f in changed:
        setattr(row, f, values[f])
    if changed and row.source_type in ("import", "agent"):
        row.user_edited = True  # a human changed an imported or agent value (a review decision alone is not an edit)
    if new_status != row.status:
        before["status"], after["status"] = row.status, new_status
        row.status = new_status
    _flush(session, kind)
    bump(session, case, actor)
    record_event(session, case, "item.updated", actor, kind.entity_type, row.id, before, after)
    session.commit()
    session.refresh(row)
    return _out(kind, row, case.revision)


def delete_item(session: Session, kind: Kind, case_id: uuid.UUID, item_id: uuid.UUID, *, expected_revision: int, actor: str | None) -> int:
    case = _mutation_context(session, case_id, expected_revision)
    row = _find(session, kind, case_id, item_id)
    before = _current(kind, row) | {"status": row.status}
    session.delete(row)
    session.flush()
    bump(session, case, actor)
    record_event(session, case, "item.deleted", actor, kind.entity_type, item_id, before=before)
    session.commit()
    return case.revision


def bulk_put(session: Session, kind: Kind, case_id: uuid.UUID, items: list[dict[str, Any]], *, expected_revision: int, actor: str | None):
    """Atomic upsert for form saves. An entry with `id` replaces that row's fields completely (unsent fields return to their
    defaults); an entry without `id` is created. Rows not mentioned are left alone. One revision increment for the whole request."""
    case = _mutation_context(session, case_id, expected_revision)
    results, created = [], 0
    for i, data in enumerate(items):
        data = dict(data)
        item_id = data.pop("id", None)
        prefix = f"items[{i}]."
        if item_id is None:
            values = validate_row(kind, data, "accepted", prefix)
            integrity.check_row(session, case_id, kind.path, values, prefix=prefix)
            row = kind.model(case_id=case_id, **values, source_type="user", status="accepted", user_edited=False)
            session.add(row)
            created += 1
            event, before, after = "item.created", None, values
        else:
            row = session.execute(select(kind.model).where(kind.model.id == item_id, kind.model.case_id == case_id)).scalar_one_or_none()
            if row is None:
                raise unprocessable("reference.cross_case", f"{kind.label} {item_id} does not exist in this case", f"{prefix}id")
            values = validate_row(kind, data, row.status, prefix)
            integrity.check_row(session, case_id, kind.path, values, prefix=prefix)
            changed = _changed(kind, row, values)
            if not changed:
                results.append(row)
                continue
            before, after = {f: old for f, (old, _) in changed.items()}, {f: values[f] for f in changed}
            for f in changed:
                setattr(row, f, values[f])
            if row.source_type in ("import", "agent"):
                row.user_edited = True
            event = "item.updated"
        _flush(session, kind)
        results.append((row, event, before, after))
    if created and _count(session, kind, case_id) > kind.max_count:
        raise unprocessable("limit.exceeded", f"at most {kind.max_count} {kind.path} per case", "items")
    if any(isinstance(r, tuple) for r in results):
        bump(session, case, actor)
        for r in results:
            if isinstance(r, tuple):
                record_event(session, case, r[1], actor, kind.entity_type, r[0].id, r[2], r[3])
    session.commit()
    rows = [r[0] if isinstance(r, tuple) else r for r in results]
    for r in rows:
        session.refresh(r)
    return [_out(kind, r, case.revision) for r in rows], case.revision


def review(session: Session, kind: Kind, case_id: uuid.UUID, decisions: list[dict[str, Any]], *, expected_revision: int, actor: str | None):
    """Accept or reject proposals (agent / import). Accepting validates completeness, so an incomplete proposal cannot enter the model."""
    case = _mutation_context(session, case_id, expected_revision)
    changed_rows = []
    for i, d in enumerate(decisions):
        prefix = f"decisions[{i}]."
        row = session.execute(select(kind.model).where(kind.model.id == d["id"], kind.model.case_id == case_id)).scalar_one_or_none()
        if row is None:
            raise unprocessable("reference.cross_case", f"{kind.label} {d['id']} does not exist in this case", f"{prefix}id")
        if row.status == d["status"]:
            continue
        if d["status"] == "accepted":
            validate_row(kind, _current(kind, row), "accepted", prefix)
        changed_rows.append((row, row.status, d["status"]))
    for row, old, new in changed_rows:
        row.status = new
    _flush(session, kind)
    if changed_rows:
        bump(session, case, actor)
        for row, old, new in changed_rows:
            record_event(session, case, "item.reviewed", actor, kind.entity_type, row.id, {"status": old}, {"status": new})
    session.commit()
    rows = [session.get(kind.model, d["id"]) for d in decisions]
    for r in rows:
        session.refresh(r)
    return [_out(kind, r, case.revision) for r in rows], case.revision
