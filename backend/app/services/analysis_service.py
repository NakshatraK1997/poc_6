"""Runs the deterministic engine on the ACCEPTED rows of a case and stores the result (api-design.md section 8).

This module is the only bridge between the database and app.finance. Nothing here calculates a financial figure:
it converts rows to engine input, calls analyse(), and writes the engine's answer.
"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import conflict, not_found, unprocessable
from app.finance import analyse, classify
from app.finance.hashing import canonical_json
from app.finance.types import (
    Adjustment, BenefitItem as EBenefit, CostItem as ECost, DriverSpec, EngineConfig, EngineInput, InputValue, ScenarioSpec,
    SensitivityConfig,
)
from app.finance.validation import validate_input
from app.models.orm import (
    BenefitItem, BusinessCase, CaseInput, CashflowPeriod, CostItem, FinancialAnalysis, Scenario, ScenarioAdjustment, ScenarioResult,
    SensitivityResult,
)
from app.services.common import lock_case, record_event, require_editable, require_revision

ROUNDING = "money 2 dp, rates 6 dp, half-even; rounding only at output"


def _s(v) -> str | None:
    return None if v is None else str(v)


def load_engine_input(session: Session, case: BusinessCase, sensitivity: SensitivityConfig | None = None,
                      include_scenarios: bool = True) -> tuple[EngineInput, dict[tuple[str, str], uuid.UUID]]:
    """Accepted rows only (financial-model.md section 1). Proposed and rejected rows never reach the engine."""
    acc = lambda m: select(m).where(m.case_id == case.id, m.status == "accepted").order_by(m.created_at, m.id)  # noqa: E731
    costs = tuple(ECost(
        id=str(r.id), name=r.name, cost_type=r.cost_type, cost_method=r.cost_method, category=r.category, amount=r.amount,
        unit_cost=r.unit_cost, volume_per_month=r.volume_per_month, volume_input_key=r.volume_input_key, quantity=r.quantity,
        volume_ramp_months=r.volume_ramp_months, frequency=r.frequency, start_month=r.start_month, end_month=r.end_month,
        annual_escalation_rate=r.annual_escalation_rate, uncertainty_low_rate=r.uncertainty_low_rate,
        uncertainty_high_rate=r.uncertainty_high_rate) for r in session.execute(acc(CostItem)).scalars())
    benefits = tuple(EBenefit(
        id=str(r.id), name=r.name, calc_method=r.calc_method, benefit_type=r.benefit_type, volume_per_month=r.volume_per_month,
        volume_input_key=r.volume_input_key, quantity_saved_per_unit=r.quantity_saved_per_unit, value_per_unit=r.value_per_unit,
        fixed_monthly_amount=r.fixed_monthly_amount, realisation_rate=r.realisation_rate, ramp_months=r.ramp_months,
        start_month=r.start_month, end_month=r.end_month, include_in_roi=r.include_in_roi, uncertainty_low_rate=r.uncertainty_low_rate,
        uncertainty_high_rate=r.uncertainty_high_rate) for r in session.execute(acc(BenefitItem)).scalars())
    inputs = {r.key: InputValue(r.value_numeric, r.unit) for r in session.execute(acc(CaseInput)).scalars() if r.value_numeric is not None}
    specs, ids = [], {}
    if include_scenarios:
        for sc in session.execute(acc(Scenario)).scalars():
            adj = session.execute(select(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == sc.id)
                                  .order_by(ScenarioAdjustment.parameter, ScenarioAdjustment.id)).scalars().all()
            specs.append(ScenarioSpec(sc.kind, sc.name, tuple(
                Adjustment(a.target_type, a.parameter, a.value, _s(a.target_id), a.target_key) for a in adj)))
            ids[(sc.kind, sc.name)] = sc.id
    inp = EngineInput(EngineConfig(case.horizon_months, case.discount_rate_annual), costs, benefits, tuple(specs), inputs,
                      sensitivity or SensitivityConfig())
    return inp, ids


def scope_of(session: Session, case: BusinessCase) -> str:
    inp, _ = load_engine_input(session, case, include_scenarios=False)
    return classify(inp.cost_items, inp.benefit_items)


def parse_sensitivity(body: dict | None) -> SensitivityConfig:
    body = body or {}
    drivers = body.get("drivers")
    cfg = SensitivityConfig()
    return SensitivityConfig(
        drivers=None if drivers is None else tuple(DriverSpec(d["driver_type"], d["parameter"], _s(d.get("driver_id"))) for d in drivers),
        low_rate=Decimal(str(body["low_rate"])) if body.get("low_rate") is not None else cfg.low_rate,
        high_rate=Decimal(str(body["high_rate"])) if body.get("high_rate") is not None else cfg.high_rate)


def run_analysis(session: Session, case_id: uuid.UUID, *, expected_revision: int | None, actor: str | None,
                 sensitivity: SensitivityConfig | None = None) -> FinancialAnalysis:
    """Validate, calculate every accepted scenario plus sensitivity, store the analysis, make it current.
    Raises the engine's 422 errors (model.empty, validation_failed). Does not change the case revision."""
    case = lock_case(session, case_id)
    if expected_revision is not None:
        require_revision(case, expected_revision)
    require_editable(case)
    inp, scenario_ids = load_engine_input(session, case, sensitivity)
    result = analyse(inp)
    session.execute(update(FinancialAnalysis).where(FinancialAnalysis.case_id == case.id, FinancialAnalysis.is_current).values(is_current=False))
    analysis = FinancialAnalysis(
        case_id=case.id, case_revision=case.revision, input_hash=result.input_hash, engine_version=result.engine_version,
        analysis_scope=result.analysis_scope,
        config={"horizon_months": case.horizon_months, "discount_rate_annual": _s(case.discount_rate_annual), "currency": case.currency,
                "rounding": ROUNDING, "sensitivity": {"drivers": None if inp.sensitivity.drivers is None else
                                                      [{"driver_type": d.driver_type, "driver_id": d.driver_id, "parameter": d.parameter} for d in inp.sensitivity.drivers],
                                                      "low_rate": str(inp.sensitivity.low_rate), "high_rate": str(inp.sensitivity.high_rate)}},
        input_snapshot=json.loads(canonical_json(inp)), warnings=[w.as_dict() for w in result.warnings], is_current=True, created_by=actor)
    session.add(analysis)
    session.flush()
    for sr in result.scenarios:
        m = sr.metrics
        row = ScenarioResult(
            analysis_id=analysis.id, scenario_id=scenario_ids.get((sr.kind, sr.name)), scenario_kind=sr.kind, scenario_name=sr.name,
            initial_investment=m.initial_investment, total_recurring_costs=m.total_recurring_costs, total_costs=m.total_costs,
            total_benefits=m.total_benefits, capacity_benefits=m.capacity_benefits, net_benefit=m.net_benefit, roi=m.roi,
            payback_months=m.payback_months, payback_status=m.payback_status, npv=m.npv,
            annual_summary=[{"year": a.year, "months": a.months, "costs": str(a.costs), "benefits": str(a.benefits), "net": str(a.net),
                             "cumulative": str(a.cumulative)} for a in sr.annual])
        session.add(row)
        session.flush()
        session.add_all(CashflowPeriod(scenario_result_id=row.id, period_index=c.period_index, one_time_cost=c.one_time_cost,
                                       recurring_cost=c.recurring_cost, benefit=c.benefit, capacity_benefit=c.capacity_benefit,
                                       net=c.net, cumulative_net=c.cumulative_net) for c in sr.cashflow)
    session.add_all(SensitivityResult(
        analysis_id=analysis.id, driver_type=s.driver_type, driver_id=uuid.UUID(s.driver_id) if s.driver_id else None, driver_label=s.driver_label,
        parameter=s.parameter, low_value=s.low_value, base_value=s.base_value, high_value=s.high_value, roi_low=s.roi_low, roi_high=s.roi_high,
        net_benefit_low=s.net_benefit_low, net_benefit_high=s.net_benefit_high, payback_low=s.payback_low, payback_high=s.payback_high,
        rank=s.rank) for s in result.sensitivity)
    if case.status in ("draft", "scoped", "modelled"):
        case.status = "analysed"  # a workflow transition, not a content change: the revision stays, so the analysis is not stale
    record_event(session, case, "analysis.created", actor, "financial_analysis", analysis.id,
                 after={"analysis_scope": result.analysis_scope, "input_hash": result.input_hash})
    session.commit()
    session.refresh(analysis)
    return analysis


# ------------------------------------------------------------------ reads
def get_analysis(session: Session, analysis_id: uuid.UUID, case_id: uuid.UUID | None = None) -> FinancialAnalysis:
    a = session.get(FinancialAnalysis, analysis_id)
    if a is None or (case_id is not None and a.case_id != case_id):
        raise not_found("Analysis")
    return a


def current_analysis(session: Session, case_id: uuid.UUID) -> FinancialAnalysis | None:
    return session.execute(select(FinancialAnalysis).where(FinancialAnalysis.case_id == case_id, FinancialAnalysis.is_current)).scalar_one_or_none()


def is_stale(session: Session, analysis: FinancialAnalysis) -> bool:
    case = session.get(BusinessCase, analysis.case_id)
    return case is None or case.revision != analysis.case_revision


def scenario_results(session: Session, analysis_id: uuid.UUID) -> list[ScenarioResult]:
    order = {"worst": 0, "expected": 1, "best": 2, "custom": 3}
    rows = session.execute(select(ScenarioResult).where(ScenarioResult.analysis_id == analysis_id)).scalars().all()
    return sorted(rows, key=lambda r: (order.get(r.scenario_kind, 9), r.scenario_name))


def sensitivity_rows(session: Session, analysis_id: uuid.UUID) -> list[SensitivityResult]:
    return list(session.execute(select(SensitivityResult).where(SensitivityResult.analysis_id == analysis_id)
                                .order_by(SensitivityResult.rank, SensitivityResult.driver_label)).scalars())


_SC_FIELDS = ("initial_investment", "total_recurring_costs", "total_costs", "total_benefits", "capacity_benefits", "net_benefit", "roi",
              "payback_months", "payback_status", "npv", "annual_summary")
_SENS_FIELDS = ("driver_type", "driver_id", "driver_label", "parameter", "low_value", "base_value", "high_value", "roi_low", "roi_high",
                "net_benefit_low", "net_benefit_high", "payback_low", "payback_high", "rank")


RUN_RATE_MONTHS = 12


def run_rate(session: Session, result_id: uuid.UUID) -> dict[str, Any]:
    """Operating cost and cash savings of the last 12 months of the horizon, summed from the engine's stored monthly cash flow.
    A display summary only: nothing here feeds back into the engine, and the figures are Decimal sums of stored engine rows."""
    from app.finance.money import money

    rows = list(session.execute(select(CashflowPeriod).where(CashflowPeriod.scenario_result_id == result_id)
                                .order_by(CashflowPeriod.period_index.desc()).limit(RUN_RATE_MONTHS)).scalars())
    annual_cost = sum((r.recurring_cost for r in rows), Decimal(0))
    annual_saving = sum((r.benefit for r in rows), Decimal(0))
    return {"basis": f"last {len(rows)} months of the horizon", "annual_operating_cost": money(annual_cost),
            "monthly_operating_cost": money(annual_cost / len(rows)) if rows else Decimal(0), "annual_savings": money(annual_saving)}


def analysis_out(session: Session, a: FinancialAnalysis) -> dict[str, Any]:
    """AnalysisOut of api-design.md section 8 (Decimals are serialised as strings by the response encoder)."""
    return {
        "id": a.id, "case_id": a.case_id, "case_revision": a.case_revision, "engine_version": a.engine_version,
        "input_hash": a.input_hash, "analysis_scope": a.analysis_scope, "is_current": a.is_current, "stale": is_stale(session, a),
        "config": a.config,
        "scenarios": [{"id": r.id, "scenario_id": r.scenario_id, "kind": r.scenario_kind, "name": r.scenario_name,
                       **{f: getattr(r, f) for f in _SC_FIELDS}, "run_rate": run_rate(session, r.id)} for r in scenario_results(session, a.id)],
        "sensitivity": [{f: getattr(s, f) for f in _SENS_FIELDS} for s in sensitivity_rows(session, a.id)],
        "warnings": a.warnings, "created_at": a.created_at,
    }


def cashflow(session: Session, a: FinancialAnalysis, scenario: str) -> list[dict[str, Any]]:
    rows = scenario_results(session, a.id)
    if scenario != "all":
        rows = [r for r in rows if r.scenario_kind == scenario]
        if not rows:
            raise not_found(f"Scenario '{scenario}' in this analysis")
    out = []
    for r in rows:
        for c in session.execute(select(CashflowPeriod).where(CashflowPeriod.scenario_result_id == r.id).order_by(CashflowPeriod.period_index)).scalars():
            out.append({"scenario": r.scenario_kind, "scenario_name": r.scenario_name, "period_index": c.period_index,
                        "one_time_cost": c.one_time_cost, "recurring_cost": c.recurring_cost, "benefit": c.benefit,
                        "capacity_benefit": c.capacity_benefit, "net": c.net, "cumulative_net": c.cumulative_net})
    return out


def require_fresh_complete(session: Session, case: BusinessCase, action: str) -> FinancialAnalysis:
    """Gate for the Risk agent and Output Builder: a current, non-stale analysis with scope combined (409 otherwise)."""
    from app.finance import ensure_complete

    a = current_analysis(session, case.id)
    if a is None:
        raise conflict("prerequisite_missing", f"Cannot {action}: run the financial analysis first")
    ensure_complete(a.analysis_scope, action)
    if is_stale(session, a):
        raise conflict("stale_analysis", f"Cannot {action}: the analysis is stale because the case changed; run it again")
    return a


# ------------------------------------------------------------------ validation (api-design.md section 4, model scope)
def validate_model(session: Session, case: BusinessCase) -> dict[str, Any]:
    from app.models.orm import Assumption

    inp, _ = load_engine_input(session, case)
    errors, _, _ = validate_input(inp)
    issues = [i.as_dict() for i in errors]
    scope = classify(inp.cost_items, inp.benefit_items)
    if scope == "empty":
        issues.append({"severity": "error", "code": "model.empty", "message": "No accepted cost or benefit items: nothing to analyse"})
    elif scope == "cost_only":
        issues.append({"severity": "warning", "code": "benefit.none", "message": "No benefits modelled: preliminary analysis only; approval and reports are blocked"})
    elif scope == "benefit_only":
        issues.append({"severity": "warning", "code": "cost.none", "message": "No costs modelled: preliminary analysis only; approval and reports are blocked"})
    for label, model in (("cost item", CostItem), ("benefit item", BenefitItem), ("assumption", Assumption), ("scenario", Scenario)):
        n = len(session.execute(select(model.id).where(model.case_id == case.id, model.status == "proposed")).all())
        if n:
            issues.append({"severity": "warning", "code": "proposal.pending", "message": f"{n} {label} proposal(s) are still waiting for review"})
    summary = {s: sum(1 for i in issues if i["severity"] == s) for s in ("error", "warning", "info")}
    return {"ok": summary["error"] == 0, "scope": scope, "issues": issues, "summary": {"errors": summary["error"], "warnings": summary["warning"], "info": summary["info"]}}
