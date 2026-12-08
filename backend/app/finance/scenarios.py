"""Scenario adjustments over the expected data (financial-model.md section 7).

Rules: matching adjustments of the same parameter compound multiplicatively; delay_months and
ramp_extra_months add. Volume, realisation and benefit multipliers are applied first, then delay and
ramp, then the formulas are evaluated by the engine. Costs are never delayed.
"""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from app.finance.money import ONE
from app.finance.types import Adjustment, BenefitItem, CostItem, Issue, ScenarioSpec


def _matches_cost(a: Adjustment, c: CostItem) -> bool:
    return a.target_type == "global" or (a.target_type == "cost_item" and a.target_id == c.id) or (
        a.target_type == "cost_category" and a.target_key == c.category)


def _matches_benefit(a: Adjustment, b: BenefitItem) -> bool:
    return a.target_type == "global" or (a.target_type == "benefit_item" and a.target_id == b.id) or (
        a.target_type == "benefit_type" and a.target_key == b.benefit_type)


def _product(adjustments, parameter: str) -> Decimal:
    out = ONE
    for a in adjustments:
        if a.parameter == parameter:
            out *= a.value
    return out


def _sum(adjustments, parameter: str) -> int:
    return int(sum((a.value for a in adjustments if a.parameter == parameter), Decimal(0)))


def adjust_cost(c: CostItem, spec: ScenarioSpec) -> CostItem:
    adj = [a for a in spec.adjustments if _matches_cost(a, c)]
    if not adj:
        return c
    volume = _product(adj, "volume_multiplier")
    cost = _product(adj, "cost_multiplier") * _product(adj, "one_time_cost_multiplier" if c.cost_type == "one_time" else "recurring_cost_multiplier")
    changes: dict = {}
    if c.cost_method == "fixed":
        if c.amount is not None:
            changes["amount"] = c.amount * cost
    else:
        if c.unit_cost is not None:
            changes["unit_cost"] = c.unit_cost * cost
        if c.cost_type == "one_time" and c.quantity is not None:
            changes["quantity"] = c.quantity * volume
        if c.cost_type == "recurring" and c.volume_per_month is not None:
            changes["volume_per_month"] = c.volume_per_month * volume
    return replace(c, **changes)


def adjust_benefit(b: BenefitItem, spec: ScenarioSpec, issues: list[Issue]) -> BenefitItem:
    adj = [a for a in spec.adjustments if _matches_benefit(a, b)]
    if not adj:
        return b
    changes: dict = {}
    volume = _product(adj, "volume_multiplier")
    if b.volume_per_month is not None:
        changes["volume_per_month"] = b.volume_per_month * volume
    rho = b.realisation_rate * _product(adj, "realisation_multiplier")
    if rho > ONE:
        rho = ONE
        issues.append(Issue("warning", "realisation.capped",
                            f"scenario '{spec.name}': realisation rate of '{b.name}' capped at 1", entity_id=b.id))
    changes["realisation_rate"] = rho
    changes["benefit_factor"] = b.benefit_factor * _product(adj, "benefit_multiplier")
    changes["start_month"] = b.start_month + _sum(adj, "delay_months")
    changes["ramp_months"] = b.ramp_months + _sum(adj, "ramp_extra_months")
    return replace(b, **changes)


def apply_scenario(spec: ScenarioSpec, costs: tuple[CostItem, ...], benefits: tuple[BenefitItem, ...]):
    """Return (adjusted costs, adjusted benefits, warnings)."""
    issues: list[Issue] = []
    return (tuple(adjust_cost(c, spec) for c in costs),
            tuple(adjust_benefit(b, spec, issues) for b in benefits), issues)
