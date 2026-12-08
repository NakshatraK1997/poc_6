"""Same-case integrity (database-design.md section 4).

The database keeps polymorphic and cross-table references free of composite foreign keys, so the service layer
verifies on every write that a row's agent_run_id, import_item_id, linked entity, source_refs ids and a
scenario's adjustment targets belong to the SAME case. A reference that exists in another case is rejected with
`reference.cross_case`; a reference that does not exist at all gets the same answer so ids from other cases cannot be probed.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.errors import ApiError, unprocessable
from app.models.orm import BenefitItem, CaseInput, CostItem, Scenario

_LINK_MODELS = {"cost_item": CostItem, "benefit_item": BenefitItem, "case_input": CaseInput, "scenario": Scenario}


def _cross_case(path: str, what: str) -> ApiError:
    return unprocessable("reference.cross_case", f"{what} does not exist in this case", path)


def assert_agent_run_in_case(session: Session, case_id: uuid.UUID, agent_run_id: uuid.UUID | None, path: str = "agent_run_id") -> None:
    if agent_run_id is None:
        return
    found = session.execute(text("select 1 from poc6.agent_runs where id = :i and case_id = :c"), {"i": agent_run_id, "c": case_id}).scalar()
    if not found:
        raise _cross_case(path, "agent run")


def assert_import_item_in_case(session: Session, case_id: uuid.UUID, import_item_id: uuid.UUID | None, path: str = "import_item_id") -> None:
    if import_item_id is None:
        return
    found = session.execute(
        text("select 1 from poc6.poc_import_items it join poc6.poc_imports im on im.id = it.import_id where it.id = :i and im.case_id = :c"),
        {"i": import_item_id, "c": case_id},
    ).scalar()
    if not found:
        raise _cross_case(path, "import item")


def assert_linked_entity_in_case(session: Session, case_id: uuid.UUID, entity_type: str | None, entity_id: uuid.UUID | None,
                                 path: str = "linked_entity_id") -> None:
    if entity_type is None or entity_id is None:
        return
    model = _LINK_MODELS[entity_type]
    found = session.execute(select(model.id).where(model.id == entity_id, model.case_id == case_id)).first()
    if not found:
        raise _cross_case(path, f"{entity_type} {entity_id}")


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def assert_source_refs_in_case(session: Session, case_id: uuid.UUID, refs: Iterable[dict], path: str = "source_refs") -> None:
    """case_input and import_item references must not point into another case.
    A reference to something that no longer exists anywhere is allowed here; validation reports it later as `source.dangling`."""
    for i, ref in enumerate(refs):
        ref_id = _as_uuid(ref.get("id"))
        if ref_id is None:
            continue
        if ref.get("type") == "case_input":
            owner = session.execute(select(CaseInput.case_id).where(CaseInput.id == ref_id)).scalar()
        elif ref.get("type") == "import_item":
            owner = session.execute(
                text("select im.case_id from poc6.poc_import_items it join poc6.poc_imports im on im.id = it.import_id where it.id = :i"),
                {"i": ref_id}).scalar()
        else:
            continue
        if owner is not None and owner != case_id:
            raise _cross_case(f"{path}[{i}].id", f"{ref['type']} {ref_id}")


def check_row(session: Session, case_id: uuid.UUID, kind_path: str, values: dict[str, Any], *,
              agent_run_id: uuid.UUID | None = None, import_item_id: uuid.UUID | None = None, prefix: str = "") -> None:
    """All same-case checks for one model row about to be written."""
    assert_agent_run_in_case(session, case_id, agent_run_id, f"{prefix}agent_run_id")
    assert_import_item_in_case(session, case_id, import_item_id, f"{prefix}import_item_id")
    assert_source_refs_in_case(session, case_id, values.get("source_refs") or [], f"{prefix}source_refs")
    if kind_path == "assumptions":
        assert_linked_entity_in_case(session, case_id, values.get("linked_entity_type"), values.get("linked_entity_id"), f"{prefix}linked_entity_id")


def assert_adjustment_targets_in_case(session: Session, case_id: uuid.UUID, adjustments: Iterable[dict]) -> None:
    """Scenario adjustment targets (cost_item / benefit_item) must be rows of the same case."""
    for i, adj in enumerate(adjustments):
        t = adj.get("target_type")
        if t in ("cost_item", "benefit_item"):
            model = CostItem if t == "cost_item" else BenefitItem
            ok = session.execute(select(model.id).where(model.id == adj.get("target_id"), model.case_id == case_id)).first()
            if not ok:
                raise _cross_case(f"adjustments[{i}].target_id", f"{t} {adj.get('target_id')}")
