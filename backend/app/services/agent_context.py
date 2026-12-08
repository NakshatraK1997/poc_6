"""Builds the exact input an agent receives (agent_runs.input_snapshot) from the database.

Read-only: agents see ACCEPTED data (plus pending proposals where stated) and engine results as read-only facts. The snapshot is
bounded by AGENT_INPUT_MAX_CHARS; truncation is recorded in it (agent-design.md section 1 rule 8).
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.finance import validation as fv
from app.models import enums as E
from app.models.orm import Assumption, BenefitItem, BusinessCase, CaseInput, CostItem, Risk, Scenario, ScenarioAdjustment
from app.services import analysis_service as an, reference_service
from app.services.common import jsonable
from app.services.structured import AgentInputError

TRUNC_MARK = " …[truncated]"
MIN_KEEP = 200


def snapshot_hash(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()).hexdigest()


# ------------------------------------------------------------------ truncation
def _string_slots(node: Any, out: list, path: tuple = ()):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("id", "key", "type") or k.endswith("_id"):
                continue
            if isinstance(v, str):
                out.append((node, k, path + (k,)))
            else:
                _string_slots(v, out, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, str):
                out.append((node, i, path + (i,)))
            else:
                _string_slots(v, out, path + (i,))


def fit_to_limit(snapshot: dict, max_chars: int) -> dict:
    """Shorten the longest text fields until the JSON fits. Raises AgentInputError if it cannot."""
    size = lambda: len(json.dumps(snapshot, ensure_ascii=False, default=str))  # noqa: E731
    original, touched = size(), []
    while size() > max_chars:
        slots: list = []
        _string_slots(snapshot, slots)
        node, k, path = max(slots, key=lambda s: len(s[0][s[1]]), default=(None, None, None))
        if node is None or len(node[k]) <= MIN_KEEP:
            raise AgentInputError(f"the input is larger than AGENT_INPUT_MAX_CHARS ({max_chars}) even after truncating text fields")
        keep = max(MIN_KEEP, len(node[k]) // 2)
        node[k] = node[k][:keep] + TRUNC_MARK
        label = ".".join(str(p) for p in path)
        if label not in touched:
            touched.append(label)
    if touched:
        snapshot["truncation"] = {"truncated": True, "fields": touched, "original_chars": original, "max_chars": max_chars}
    return snapshot


# ------------------------------------------------------------------ shared blocks
def _val(i: CaseInput):
    return str(i.value_numeric) if i.value_numeric is not None else i.value_text


def _accepted(session: Session, model, case_id):
    return session.execute(select(model).where(model.case_id == case_id, model.status == "accepted").order_by(model.created_at, model.id)).scalars().all()


def _common(session: Session, case: BusinessCase, settings: Settings) -> dict[str, Any]:
    inputs = _accepted(session, CaseInput, case.id)
    catalog = [{"type": "case_input", "id": str(i.id), "label": i.label} for i in inputs]
    for field in ("use_case_description", "scope_summary"):
        if getattr(case, field):
            catalog.append({"type": "user_note", "id": field, "label": field.replace("_", " ")})
    return {
        "case": {"title": case.title, "mode": case.mode, "company_name": case.company_name, "industry": case.industry,
                 "use_case_title": case.use_case_title, "use_case_description": case.use_case_description,
                 "scope_summary": case.scope_summary, "out_of_scope": case.out_of_scope, "currency": case.currency,
                 "horizon_months": case.horizon_months},
        "inputs": [{"id": str(i.id), "key": i.key, "label": i.label, "category": i.category, "value": _val(i), "unit": i.unit,
                    "source_type": i.source_type} for i in inputs],
        "volume_keys": [i.key for i in inputs if i.value_numeric is not None and i.unit and fv.PER_MONTH_UNIT.search(i.unit)],
        "assumptions": [{"id": str(a.id), "statement": a.statement, "category": a.category, "impact_level": a.impact_level,
                         "validated": a.validated} for a in _accepted(session, Assumption, case.id)],
        "source_catalog": catalog,
        "import_context": None,  # POC 4 import is not part of this stage
        "limits": {"benefit_realisation_cap": None if settings.benefit_realisation_cap is None else str(settings.benefit_realisation_cap)},
    }


def _not_rejected(session: Session, model, case_id):
    return session.execute(select(model).where(model.case_id == case_id, model.status != "rejected").order_by(model.created_at, model.id)).scalars().all()


def _cost_row(c: CostItem) -> dict[str, Any]:
    return {"id": str(c.id), "name": c.name, "category": c.category, "cost_type": c.cost_type, "cost_method": c.cost_method, "status": c.status,
            "amount": c.amount, "unit_cost": c.unit_cost, "volume_per_month": c.volume_per_month, "volume_input_key": c.volume_input_key,
            "quantity": c.quantity, "frequency": c.frequency, "start_month": c.start_month}


def _benefit_row(b: BenefitItem) -> dict[str, Any]:
    return {"id": str(b.id), "name": b.name, "benefit_type": b.benefit_type, "calc_method": b.calc_method, "status": b.status,
            "volume_input_key": b.volume_input_key, "volume_per_month": b.volume_per_month, "quantity_saved_per_unit": b.quantity_saved_per_unit,
            "value_per_unit": b.value_per_unit, "fixed_monthly_amount": b.fixed_monthly_amount, "realisation_rate": b.realisation_rate,
            "include_in_roi": b.include_in_roi, "start_month": b.start_month}


def adjustment_rules() -> dict[str, Any]:
    allowed = {}
    for p in sorted(fv.MULTIPLIERS | fv.MONTH_PARAMS):
        allowed[p] = sorted(fv.BENEFIT_TARGETS if p in fv.BENEFIT_ONLY_PARAMS else fv.COST_TARGETS if p in fv.COST_ONLY_PARAMS
                            else fv.BENEFIT_TARGETS | fv.COST_TARGETS)
    return {"allowed_targets": allowed, "multiplier_max": int(fv.MULT_MAX), "month_max": 24}


def sensitivity_catalogue(costs: list[CostItem], benefits: list[BenefitItem]) -> list[dict[str, Any]]:
    """Drivers the engine can vary (mirrors finance.engine driver catalogue; the engine still validates the choice)."""
    out: list[dict[str, Any]] = []
    for b in benefits:
        if not b.include_in_roi:
            continue
        if b.calc_method != "fixed_monthly":
            if b.volume_per_month is not None or b.volume_input_key:
                out.append({"driver_type": "benefit_item", "driver_id": str(b.id), "parameter": "volume", "label": b.name})
            if b.value_per_unit is not None:
                out.append({"driver_type": "benefit_item", "driver_id": str(b.id), "parameter": "value_per_unit", "label": b.name})
            if b.quantity_saved_per_unit is not None:
                out.append({"driver_type": "benefit_item", "driver_id": str(b.id), "parameter": "quantity_saved", "label": b.name})
        out.append({"driver_type": "benefit_item", "driver_id": str(b.id), "parameter": "realisation_rate", "label": b.name})
    for c in costs:
        if c.cost_method == "fixed":
            if c.amount is not None:
                out.append({"driver_type": "cost_item", "driver_id": str(c.id), "parameter": "amount", "label": c.name})
        else:
            if c.unit_cost is not None:
                out.append({"driver_type": "cost_item", "driver_id": str(c.id), "parameter": "unit_cost", "label": c.name})
            if c.quantity is not None or c.volume_per_month is not None or c.volume_input_key:
                out.append({"driver_type": "cost_item", "driver_id": str(c.id), "parameter": "volume", "label": c.name})
    out.append({"driver_type": "global", "driver_id": None, "parameter": "delay_months", "label": "Benefit start delay"})
    return out


# ------------------------------------------------------------------ placeholders (Output Builder)
def _money(v: Decimal, cur: str) -> str:
    return f"{cur} {v:,.2f}"


def placeholder_values(session: Session, case: BusinessCase, analysis) -> dict[str, str]:
    """Display strings for {{placeholders}}. Formatting of engine results only - no calculation."""
    out: dict[str, str] = {"case.horizon_months": f"{case.horizon_months} months", "case.currency": case.currency}
    for r in an.scenario_results(session, analysis.id):
        if r.scenario_kind not in ("worst", "expected", "best"):
            continue
        k = r.scenario_kind
        for f in ("net_benefit", "total_costs", "total_benefits", "initial_investment", "total_recurring_costs", "capacity_benefits"):
            out[f"{k}.{f}"] = _money(getattr(r, f), case.currency)
        out[f"{k}.roi"] = "n/a" if r.roi is None else f"{(r.roi * 100).quantize(Decimal('0.1'))}%"
        out[f"{k}.payback_months"] = {
            "reached": f"{r.payback_months} months", "immediate": "immediate (no upfront outlay)",
            "not_reached": "not reached within the horizon", "no_benefit": "not applicable (no benefits modelled)"}[r.payback_status]
        if r.npv is not None:
            out[f"{k}.npv"] = _money(r.npv, case.currency)
    for i in _accepted(session, CaseInput, case.id):
        if i.value_numeric is not None:
            out[f"input.{i.key}"] = f"{format(i.value_numeric.normalize(), 'f')} {i.unit or ''}".strip()
    return out


_PH = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")


def resolve(text: str, values: dict[str, str]) -> str:
    return _PH.sub(lambda m: values.get(m.group(1), m.group(0)), text)


# ------------------------------------------------------------------ per agent
def build_snapshot(session: Session, case_id, agent: str, settings: Settings) -> tuple[dict[str, Any], int]:
    """Returns (snapshot, case revision read). Uses one REPEATABLE READ transaction so revision and rows are consistent."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    case = session.get(BusinessCase, case_id)
    if case is None:
        from app.errors import not_found
        raise not_found("Business case")
    snap = _common(session, case, settings)
    if agent == "scoper":
        snap["existing_assumptions"] = snap.pop("assumptions")
    elif agent == "cost_modeller":
        snap["existing_cost_items"] = [_cost_row(c) for c in _not_rejected(session, CostItem, case.id)]
        _references(session, case, snap, E.COST_LIBRARIES)
    elif agent == "benefit_modeller":
        snap["existing_benefit_items"] = [_benefit_row(b) for b in _not_rejected(session, BenefitItem, case.id)]
        _references(session, case, snap, E.BENEFIT_LIBRARIES)
    elif agent == "risk_sensitivity":
        _risk(session, case, snap)
    elif agent == "output_builder":
        _output(session, case, snap)
    return fit_to_limit(jsonable(snap), settings.agent_input_max_chars), case.revision


def _references(session: Session, case: BusinessCase, snap: dict, libraries: tuple[str, ...]) -> None:
    """Configured pricing / benchmark rows the modeller may cite (source_refs type 'reference'). Empty means: no price or benchmark may be stated."""
    rows = reference_service.agent_entries(session, libraries, case.industry)
    snap["reference_data"] = rows
    snap["source_catalog"] += [{"type": "reference", "id": r["id"], "label": r["name"]} for r in rows]
    if not rows:
        snap["reference_data_notice"] = "No pricing/benchmark library rows are configured for this case: every amount or rate you propose is an unconfirmed ai_inferred estimate."


def _risk(session: Session, case: BusinessCase, snap: dict) -> None:
    analysis = an.require_fresh_complete(session, case, "run the Risk & Sensitivity Analyst")
    costs, benefits = _accepted(session, CostItem, case.id), _accepted(session, BenefitItem, case.id)
    expected = next((r for r in an.scenario_results(session, analysis.id) if r.scenario_kind == "expected"), None)
    snap["model"] = {"cost_items": [_cost_row(c) for c in costs], "benefit_items": [_benefit_row(b) for b in benefits],
                     "assumptions": snap.pop("assumptions")}
    snap["analysis_id"] = str(analysis.id)
    snap["expected_result"] = None if expected is None else {
        f: getattr(expected, f) for f in ("total_costs", "total_benefits", "net_benefit", "roi", "payback_months", "payback_status", "npv")}
    snap["analysis_warnings"] = [w["code"] for w in analysis.warnings]
    snap["sensitivity_catalogue"] = sensitivity_catalogue(costs, benefits)
    snap["adjustment_rules"] = adjustment_rules()


def _output(session: Session, case: BusinessCase, snap: dict) -> None:
    analysis = an.require_fresh_complete(session, case, "run the Output Builder")
    costs, benefits = _not_rejected(session, CostItem, case.id), _not_rejected(session, BenefitItem, case.id)
    risks = _not_rejected(session, Risk, case.id)
    scenarios = _not_rejected(session, Scenario, case.id)
    assumptions = _not_rejected(session, Assumption, case.id)
    meta = lambda x: {"name": x.name, "status": x.status, "source_type": x.source_type, "evidence_type": x.evidence_type,  # noqa: E731
                      "confidence": x.confidence, "rationale": x.rationale}
    snap["model"] = {
        "cost_items": [{**meta(c), "category": c.category, "cost_type": c.cost_type} for c in costs],
        "benefit_items": [{**meta(b), "benefit_type": b.benefit_type, "include_in_roi": b.include_in_roi} for b in benefits],
        "assumptions": [{"statement": a.statement, "status": a.status, "validated": a.validated, "impact_level": a.impact_level} for a in assumptions],
    }
    snap["risks"] = [{"title": r.title, "description": r.description, "category": r.category, "likelihood": r.likelihood, "impact": r.impact,
                      "mitigation": r.mitigation, "status": r.status} for r in risks]
    snap["scenarios"] = []
    for s in scenarios:
        adj = session.execute(select(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == s.id)).scalars().all()
        snap["scenarios"].append({"kind": s.kind, "name": s.name, "status": s.status, "rationale": s.rationale,
                                  "adjustments": [{"parameter": a.parameter, "target_type": a.target_type, "value": a.value} for a in adj]})
    results = an.scenario_results(session, analysis.id)
    by_kind = {r.scenario_kind: r for r in results if r.scenario_kind in ("worst", "expected", "best")}
    snap["analysis"] = {"id": str(analysis.id), "scope": analysis.analysis_scope, "warnings": [w["message"] for w in analysis.warnings],
                        "scenarios": [{"kind": r.scenario_kind, "name": r.scenario_name, "net_benefit": r.net_benefit, "roi": r.roi,
                                       "payback_status": r.payback_status} for r in results],
                        "sensitivity_ranking": [s.driver_label for s in an.sensitivity_rows(session, analysis.id)[:5]]}
    snap["placeholders"] = sorted(placeholder_values(session, case, analysis))
    exp, worst = by_kind.get("expected"), by_kind.get("worst")
    accepted_items = [x for x in (*costs, *benefits) if x.status == "accepted"]
    triggers = []
    if any(x.evidence_type == "ai_inferred" or x.source_type == "agent" for x in accepted_items):
        triggers.append("ai_estimates")
    if any(a.status == "accepted" and not a.validated for a in assumptions):
        triggers.append("unvalidated_assumptions")
    if any(x.status == "proposed" for x in (*costs, *benefits, *assumptions, *risks, *scenarios)):
        triggers.append("pending_proposals")
    if any(x.confidence == "low" for x in accepted_items):
        triggers.append("low_confidence")
    if analysis.warnings:
        triggers.append("engine_warnings")
    snap["verdict_facts"] = {
        "scope": analysis.analysis_scope, "expected_net_benefit": str(exp.net_benefit), "expected_roi": None if exp.roi is None else str(exp.roi),
        "worst_net_benefit": None if worst is None else str(worst.net_benefit),
        "worst_payback_status": None if worst is None else worst.payback_status, "limitation_triggers": triggers}
    snap["analysis_run_id"] = str(analysis.id)
