"""Turns a succeeded agent run into PROPOSED rows (agent-design.md section 1 rule 5) and reviews risks / scenarios.

Guarantees (all covered by tests):
  * only INSERTs: an accepted row is never updated, replaced or deleted by an agent run;
  * rows get source_type='agent', agent_run_id, source_refs from the run, and status 'proposed' ('accepted' only with auto_accept);
  * one transaction and one revision bump per apply; idempotent through agent_runs.proposals_applied;
  * a run read at an older revision needs force=true (409 stale_input);
  * earlier unreviewed proposals of the same agent are marked rejected (superseded).
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError, conflict, not_found, unprocessable
from app.finance.types import Adjustment, ScenarioSpec
from app.finance.validation import check_adjustments
from app.models.orm import (
    AgentRun, Assumption, BenefitItem, BusinessCase, CaseInput, CostItem, Risk, Scenario, ScenarioAdjustment,
)
from app.services import integrity, item_service
from app.services.common import bump, lock_case, record_event, require_editable, require_revision
from app.services.item_service import KINDS

APPLICABLE = ("scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity")
STATUS_ORDER = ("draft", "scoped", "modelled", "analysed")


def advance_status(case: BusinessCase, target: str) -> None:
    """Workflow status only moves forward among draft < scoped < modelled < analysed; other statuses are never touched."""
    if case.status in STATUS_ORDER and STATUS_ORDER.index(target) > STATUS_ORDER.index(case.status):
        case.status = target


def _bullets(lines: list[str]) -> str:
    return "\n".join(f"- {x}" for x in lines)


def _supersede(session: Session, case: BusinessCase, run: AgentRun, models: tuple, actor: str | None) -> int:
    n = 0
    for model in models:
        old_runs = select(AgentRun.id).where(AgentRun.case_id == case.id, AgentRun.agent == run.agent, AgentRun.id != run.id)
        rows = session.execute(select(model).where(model.case_id == case.id, model.status == "proposed", model.source_type == "agent",
                                                   model.user_edited.is_(False), model.agent_run_id.in_(old_runs))).scalars().all()
        for r in rows:
            r.status = "rejected"
            record_event(session, case, "item.superseded", actor, model.__tablename__, r.id, {"status": "proposed"}, {"status": "rejected"})
            n += 1
    return n


def _add(session: Session, kind_path: str, case: BusinessCase, data: dict, run: AgentRun, status: str, counts: dict) -> Any:
    kind = KINDS[kind_path]
    values = item_service.validate_row(kind, data, "accepted")  # a proposal must be complete enough to be accepted later
    if item_service._count(session, kind, case.id) >= kind.max_count:
        raise unprocessable("limit.exceeded", f"at most {kind.max_count} {kind.path} per case", kind.path)
    integrity.check_row(session, case.id, kind.path, values, agent_run_id=run.id)
    row = kind.model(case_id=case.id, **values, source_type="agent", status=status, agent_run_id=run.id, user_edited=False)
    session.add(row)
    counts[kind_path] = counts.get(kind_path, 0) + 1
    return row


def _assumptions(session, case, run, status, counts, items: list[dict]) -> None:
    for a in items:
        data = {"statement": a["statement"], "category": a["category"], "impact_level": a["impact_level"], "validated": False,
                "source_refs": a.get("source_refs", [])}
        _add(session, "assumptions", case, data, run, status, counts)


def _driver_ref_ok(session: Session, case_id, ref: dict) -> bool:
    model = {"cost_item": CostItem, "benefit_item": BenefitItem, "case_input": CaseInput, "assumption": Assumption}[ref["type"]]
    return session.execute(select(model.id).where(model.id == uuid.UUID(ref["id"]), model.case_id == case_id)).first() is not None


def _apply_risk(session: Session, case: BusinessCase, run: AgentRun, status: str, counts: dict) -> None:
    out = run.output
    for i, r in enumerate(out["risks"]):
        for j, ref in enumerate(r["affected_driver_refs"]):
            if not _driver_ref_ok(session, case.id, ref):
                raise unprocessable("reference.cross_case", f"{ref['type']} {ref['id']} does not exist in this case", f"risks[{i}].affected_driver_refs[{j}]")
        integrity.assert_source_refs_in_case(session, case.id, r.get("source_refs") or [], f"risks[{i}].source_refs")
        session.add(Risk(case_id=case.id, title=r["title"], description=r["description"], category=r["category"], likelihood=r["likelihood"],
                         impact=r["impact"], affected_driver_refs=r["affected_driver_refs"], mitigation=r.get("mitigation"),
                         source_type="agent", status=status, agent_run_id=run.id, source_refs=r.get("source_refs") or [], user_edited=False))
        counts["risks"] = counts.get("risks", 0) + 1
    cost_ids = {str(x) for x in session.execute(select(CostItem.id).where(CostItem.case_id == case.id, CostItem.status == "accepted")).scalars()}
    ben_ids = {str(x) for x in session.execute(select(BenefitItem.id).where(BenefitItem.case_id == case.id, BenefitItem.status == "accepted")).scalars()}
    for i, s in enumerate(out["scenarios"]):
        spec = ScenarioSpec("custom", s["kind"], tuple(Adjustment(a["target_type"], a["parameter"], Decimal(str(a["value"])),
                                                                  a.get("target_id"), a.get("target_key")) for a in s["adjustments"]))
        problems = check_adjustments(spec, cost_ids, ben_ids, f"scenarios[{i}]")
        if problems:
            raise unprocessable(problems[0].code, problems[0].message, problems[0].path)
        sc = Scenario(case_id=case.id, kind="custom", name=f"AI {s['kind']} case", rationale=s["rationale"], source_type="agent", status=status,
                      description=f"AI proposal for the {s['kind']} case (agent run {run.id}); a custom scenario, the standard {s['kind']} scenario is unchanged",
                      agent_run_id=run.id, source_refs=[], user_edited=False)
        session.add(sc)
        session.flush()
        for a in s["adjustments"]:
            session.add(ScenarioAdjustment(scenario_id=sc.id, target_type=a["target_type"], target_id=a.get("target_id"), target_key=a.get("target_key"),
                                           parameter=a["parameter"], value=Decimal(str(a["value"])), rationale=a["rationale"], source_refs=a.get("source_refs") or []))
        counts["scenarios"] = counts.get("scenarios", 0) + 1


def apply_runs(session: Session, case_id: uuid.UUID, run_ids: list[uuid.UUID], *, actor: str | None, auto_accept: bool = False, force: bool = False,
               expected_revision: int | None = None, confirm_scope: bool = False, overwrite_scope: bool = False,
               scope_summary: str | None = None, out_of_scope: str | None = None) -> dict[str, Any]:
    case = lock_case(session, case_id)
    if expected_revision is not None:
        require_revision(case, expected_revision)
    require_editable(case)
    runs = []
    for rid in run_ids:
        run = session.get(AgentRun, rid)
        if run is None or run.case_id != case_id:
            raise not_found("Agent run")
        if run.status != "succeeded":
            raise conflict("run_not_succeeded", f"agent run {rid} is {run.status}; only a succeeded run can be applied")
        if run.agent not in APPLICABLE:
            raise conflict("not_applicable", f"the {run.agent} run produces a draft narrative, not proposals")
        runs.append(run)
    pending = [r for r in runs if not r.proposals_applied]
    if not pending and not confirm_scope:
        return {"created": {}, "superseded": 0, "already_applied": True, "revision": case.revision}
    if any(r.case_revision != case.revision for r in pending) and not force:
        raise ApiError(409, "stale_input", "The case changed after the agent read it; re-run the agent or apply with force=true",
                       current_revision=case.revision, run_revision=pending[0].case_revision)
    status = "accepted" if auto_accept else "proposed"
    counts: dict[str, int] = {}
    superseded = 0
    for run in pending:
        out = run.output or {}
        if run.agent == "scoper":
            superseded += _supersede(session, case, run, (Assumption,), actor)
            _assumptions(session, case, run, status, counts, out.get("assumptions", []))
        elif run.agent == "cost_modeller":
            superseded += _supersede(session, case, run, (CostItem, Assumption), actor)
            for c in out["cost_items"]:
                _add(session, "cost-items", case, c, run, status, counts)
            _assumptions(session, case, run, status, counts, out.get("assumptions", []))
        elif run.agent == "benefit_modeller":
            superseded += _supersede(session, case, run, (BenefitItem, Assumption), actor)
            for b in out["benefit_items"]:
                _add(session, "benefit-items", case, b, run, status, counts)
            _assumptions(session, case, run, status, counts, out.get("assumptions", []))
        elif run.agent == "risk_sensitivity":
            superseded += _supersede(session, case, run, (Risk, Scenario), actor)
            _apply_risk(session, case, run, status, counts)
        session.flush()
        run.proposals_applied = True
    if confirm_scope:
        scoper = next((r for r in runs if r.agent == "scoper"), None)
        if scoper is None:
            raise unprocessable("scope.no_scoper_run", "confirm_scope needs a Scoper run", "confirm_scope")
        _confirm_scope(session, case, scoper, overwrite_scope, scope_summary, out_of_scope, actor)
    bump(session, case, actor)
    record_event(session, case, "agent.proposals_applied", actor, "agent_run", pending[0].id if pending else runs[0].id,
                 after={"runs": [str(r.id) for r in runs], "created": counts, "status": status, "superseded": superseded})
    session.commit()
    return {"created": counts, "superseded": superseded, "already_applied": False, "revision": case.revision}


def _confirm_scope(session, case: BusinessCase, run: AgentRun, overwrite: bool, summary: str | None, out_of_scope: str | None, actor) -> None:
    """Checkpoint 1: the human confirms the Scoper's scope; only then do case fields change."""
    out = run.output or {}
    new_summary = summary if summary is not None else out.get("scope_summary")
    new_out = out_of_scope if out_of_scope is not None else _bullets(out.get("out_of_scope", []))
    before, after = {}, {}
    for field, value in (("scope_summary", new_summary), ("out_of_scope", new_out)):
        if not value:
            continue
        current = getattr(case, field)
        if current and current != value and not overwrite:
            continue  # never overwrite text a person wrote unless they ask for it
        if current != value:
            before[field], after[field] = current, value
            setattr(case, field, value)
    advance_status(case, "scoped")
    if after:
        record_event(session, case, "case.scope_confirmed", actor, "business_case", case.id, before, after)


# ------------------------------------------------------------------ reads and review of risks / scenarios
def list_rows(session: Session, model, case_id: uuid.UUID, status: str | None, limit: int, offset: int):
    stmt = select(model).where(model.case_id == case_id)
    if status:
        stmt = stmt.where(model.status == status)
    return session.execute(stmt.order_by(model.created_at, model.id).offset(offset).limit(limit + 1)).scalars().all()


def adjustments_of(session: Session, scenario_id: uuid.UUID) -> list[ScenarioAdjustment]:
    return list(session.execute(select(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == scenario_id)
                                .order_by(ScenarioAdjustment.parameter, ScenarioAdjustment.id)).scalars())


def review(session: Session, model, case_id: uuid.UUID, decisions: list[dict], *, expected_revision: int, actor: str | None) -> tuple[list, int]:
    """Accept or reject proposed risks / scenarios. Accepting a scenario re-validates its adjustments against accepted items."""
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    require_editable(case)
    changed = []
    for i, d in enumerate(decisions):
        row = session.execute(select(model).where(model.id == d["id"], model.case_id == case_id)).scalar_one_or_none()
        if row is None:
            raise unprocessable("reference.cross_case", f"{model.__tablename__} {d['id']} does not exist in this case", f"decisions[{i}].id")
        if row.status == d["status"]:
            continue
        if d["status"] == "accepted" and model is Scenario:
            cost_ids = {str(x) for x in session.execute(select(CostItem.id).where(CostItem.case_id == case_id, CostItem.status == "accepted")).scalars()}
            ben_ids = {str(x) for x in session.execute(select(BenefitItem.id).where(BenefitItem.case_id == case_id, BenefitItem.status == "accepted")).scalars()}
            spec = ScenarioSpec(row.kind, row.name, tuple(Adjustment(a.target_type, a.parameter, a.value, None if a.target_id is None else str(a.target_id), a.target_key)
                                                          for a in adjustments_of(session, row.id)))
            problems = check_adjustments(spec, cost_ids, ben_ids, f"decisions[{i}]")
            if problems:
                raise unprocessable(problems[0].code, problems[0].message, problems[0].path)
        changed.append((row, row.status, d["status"]))
    for row, _, new in changed:
        row.status = new
    session.flush()
    if changed:
        bump(session, case, actor)
        for row, old, new in changed:
            record_event(session, case, "item.reviewed", actor, model.__tablename__, row.id, {"status": old}, {"status": new})
    session.commit()
    rows = [session.get(model, d["id"]) for d in decisions]
    return rows, case.revision


def proposed_count(session: Session, case_id: uuid.UUID, models: tuple) -> int:
    return sum(session.execute(select(func.count()).select_from(m).where(m.case_id == case_id, m.status == "proposed")).scalar_one() for m in models)
