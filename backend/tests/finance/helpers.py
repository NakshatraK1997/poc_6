from __future__ import annotations

from decimal import Decimal

from app.finance.types import (
    Adjustment, BenefitItem, CostItem, EngineConfig, EngineInput, ScenarioSpec, SensitivityConfig,
)

D = Decimal


def worked_costs() -> tuple[CostItem, ...]:
    """financial-model.md section 11: one-time 120,000 at t=0 and 4,000 per month from month 1."""
    return (
        CostItem(id="c1", name="Build", cost_type="one_time", category="development", amount=D("120000")),
        CostItem(id="c2", name="Run", cost_type="recurring", category="support_maintenance", amount=D("4000"), frequency="monthly", start_month=1),
    )


def worked_benefit(**over) -> BenefitItem:
    base = dict(id="b1", name="Case handling time", calc_method="time_x_rate", benefit_type="time_saving",
                volume_per_month=D("2000"), quantity_saved_per_unit=D("15"), value_per_unit=D("40"),
                realisation_rate=D("0.7"), ramp_months=3, start_month=1)
    return BenefitItem(**(base | over))


WORST = ScenarioSpec("worst", "Worst", (
    Adjustment("global", "benefit_multiplier", D("0.6")),
    Adjustment("global", "cost_multiplier", D("1.2")),
    Adjustment("global", "delay_months", D(2)),
))
BEST = ScenarioSpec("best", "Best", (
    Adjustment("global", "benefit_multiplier", D("1.2")),
    Adjustment("global", "cost_multiplier", D("0.9")),
))
EXPECTED = ScenarioSpec("expected", "Expected")


def make_input(costs=None, benefits=None, scenarios=(WORST, EXPECTED, BEST), horizon=36, discount=None, inputs=None,
               sensitivity=SensitivityConfig()) -> EngineInput:
    return EngineInput(
        config=EngineConfig(horizon, discount),
        cost_items=tuple(worked_costs() if costs is None else costs),
        benefit_items=tuple((worked_benefit(),) if benefits is None else benefits),
        scenarios=tuple(scenarios), inputs=inputs or {}, sensitivity=sensitivity,
    )


def scenario(result, kind: str):
    return next(s for s in result.scenarios if s.kind == kind)
