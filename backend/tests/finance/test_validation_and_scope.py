"""Engine input validation (financial-model.md 9.2, 9.3) and the three analysis-scope conditions (9.1)."""
from __future__ import annotations

import pytest

from app.finance import (
    COMBINED, BENEFIT_ONLY, COST_ONLY, EMPTY, EngineValidationError, ModelEmptyError, ScopeIncompleteError, analyse, classify,
    ensure_analysable, ensure_complete,
)
from app.finance.types import Adjustment, BenefitItem, CostItem, EngineConfig, EngineInput, InputValue, ScenarioSpec
from tests.finance.helpers import D, make_input, worked_benefit, worked_costs


def codes(**kw):
    with pytest.raises(EngineValidationError) as err:
        analyse(make_input(**kw))
    return {i.code for i in err.value.issues}


def fixed(**o):
    return CostItem(**({"id": "x", "name": "x", "cost_type": "one_time", "amount": D("1")} | o))


# ------------------------------------------------------------------ scope
def test_classify_the_three_conditions_plus_empty():
    cost, ben = worked_costs()[0], worked_benefit()
    assert classify([cost], [ben]) == COMBINED
    assert classify([cost], []) == COST_ONLY
    assert classify([], [ben]) == BENEFIT_ONLY
    assert classify([], []) == EMPTY


def test_capacity_only_benefit_does_not_count_as_benefit_present():
    cap = worked_benefit(include_in_roi=False)
    assert classify([worked_costs()[0]], [cap]) == COST_ONLY
    assert classify([], [cap]) == EMPTY


def test_empty_is_rejected():
    with pytest.raises(ModelEmptyError):
        ensure_analysable(EMPTY)
    with pytest.raises(ModelEmptyError):
        analyse(make_input(costs=[], benefits=[]))


@pytest.mark.parametrize("scope", [COST_ONLY, BENEFIT_ONLY])
def test_partial_scope_is_analysable_but_blocks_approval_reports_agents(scope):
    ensure_analysable(scope)
    for action in ("approve the case", "generate the final report", "run the Risk agent", "run the Output Builder"):
        with pytest.raises(ScopeIncompleteError) as err:
            ensure_complete(scope, action)
        assert err.value.code == "scope_incomplete" and err.value.http_status == 409 and action in str(err.value)


def test_combined_scope_allows_everything():
    ensure_analysable(COMBINED)
    ensure_complete(COMBINED, "approve the case")


def test_analysis_result_carries_scope_and_warning_for_partial_scopes():
    assert analyse(make_input(benefits=[])).analysis_scope == COST_ONLY
    assert analyse(make_input(costs=[])).analysis_scope == BENEFIT_ONLY
    assert analyse(make_input()).analysis_scope == COMBINED
    assert not [w for w in analyse(make_input()).warnings if w.code in ("benefit.none", "cost.none")]


# ------------------------------------------------------------------ errors
def test_float_input_is_rejected():
    with pytest.raises(TypeError, match="float"):
        analyse(make_input(costs=[fixed(amount=1.5)]))


@pytest.mark.parametrize("horizon", [11, 61, 0, -1])
def test_horizon_outside_12_to_60(horizon):
    assert "value.out_of_range" in codes(horizon=horizon)


@pytest.mark.parametrize("horizon", [12, 60])
def test_horizon_boundaries_are_valid(horizon):
    assert analyse(make_input(horizon=horizon)).analysis_scope == COMBINED


@pytest.mark.parametrize("rate", [D("-0.01"), D("1.01")])
def test_discount_rate_range(rate):
    assert "value.out_of_range" in codes(discount=rate)


@pytest.mark.parametrize("override", [
    {"amount": D("-1")}, {"amount": D("1000000000001")}, {"annual_escalation_rate": D("1.01")}, {"annual_escalation_rate": D("-0.1")},
    {"start_month": 61}, {"start_month": -1}, {"volume_ramp_months": 37},
    {"cost_type": "recurring", "frequency": "monthly", "start_month": 5, "end_month": 4},
    {"cost_type": "recurring", "frequency": "monthly", "start_month": 1, "end_month": 37},
    {"cost_type": "recurring", "frequency": "monthly", "start_month": 37},
    {"uncertainty_low_rate": D("0.8")}, {"uncertainty_low_rate": D("1.1"), "uncertainty_high_rate": D("1.2")},
    {"uncertainty_low_rate": D("0.8"), "uncertainty_high_rate": D("5.1")},
])
def test_cost_value_ranges(override):
    assert "value.out_of_range" in codes(costs=[fixed(**override)])


@pytest.mark.parametrize("override,code", [
    ({"cost_type": "recurring"}, "cost.frequency_required"),
    ({"frequency": "monthly"}, "cost.frequency_not_allowed"),
    ({"cost_type": "bogus"}, "enum.invalid"), ({"cost_method": "bogus"}, "enum.invalid"),
    ({"cost_type": "recurring", "frequency": "weekly"}, "enum.invalid"),
    ({"amount": None}, "cost.amount_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "quantity": D("5")}, "cost.unit_cost_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": D("1")}, "cost.quantity_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": D("1"), "cost_type": "recurring", "frequency": "monthly"}, "cost.volume_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": D("1"), "volume_per_month": D("5"), "cost_type": "recurring", "frequency": "quarterly"}, "cost.variable_frequency"),
    ({"end_month": 3}, "cost.end_month_not_allowed"),
])
def test_cost_rule_errors(override, code):
    assert code in codes(costs=[fixed(**override)])


@pytest.mark.parametrize("override,code", [
    ({"realisation_rate": D("1.01")}, "value.out_of_range"), ({"realisation_rate": D("-0.1")}, "value.out_of_range"),
    ({"start_month": 0}, "value.out_of_range"), ({"start_month": 61}, "value.out_of_range"), ({"ramp_months": 37}, "value.out_of_range"),
    ({"quantity_saved_per_unit": D("1000001")}, "value.out_of_range"), ({"value_per_unit": D("-1")}, "value.out_of_range"),
    ({"volume_per_month": D("1000000001")}, "value.out_of_range"), ({"start_month": 5, "end_month": 4}, "value.out_of_range"),
    ({"calc_method": "bogus"}, "enum.invalid"),
    ({"volume_per_month": None}, "benefit.missing_volume"), ({"quantity_saved_per_unit": None}, "benefit.missing_quantity"),
    ({"value_per_unit": None}, "benefit.missing_value"),
    ({"calc_method": "fixed_monthly"}, "benefit.missing_amount"),
])
def test_benefit_errors(override, code):
    assert code in codes(benefits=[worked_benefit(**override)])


def test_fixed_monthly_amount_range():
    item = BenefitItem(id="f", name="f", calc_method="fixed_monthly", fixed_monthly_amount=D("1000000000001"))
    assert "value.out_of_range" in codes(benefits=[item])


def test_every_benefit_starting_after_horizon_is_an_error_but_one_late_benefit_is_not():
    assert "benefit.after_horizon" in codes(horizon=12, benefits=[worked_benefit(start_month=13)])
    r = analyse(make_input(horizon=12, benefits=[worked_benefit(), worked_benefit(id="late", start_month=20)]))
    assert scenario_total(r, "expected") == scenario_total(analyse(make_input(horizon=12, benefits=[worked_benefit()])), "expected")


def scenario_total(result, kind):
    return next(s for s in result.scenarios if s.kind == kind).metrics.total_benefits


def test_volume_input_key_missing_or_not_per_month():
    ben = worked_benefit(volume_per_month=None, volume_input_key="monthly_volume")
    assert "input.missing_key" in codes(benefits=[ben])
    assert "input.missing_key" in codes(benefits=[ben], inputs={"monthly_volume": InputValue(None, "cases/month")})
    for unit in ("cases/year", "cases", None, "cases/month extra"):
        assert "input.unit_not_monthly" in codes(benefits=[ben], inputs={"monthly_volume": InputValue(D("10"), unit)})
    for unit in ("cases/month", "cases per month", "CASES/MONTH", "cases / month"):
        analyse(make_input(benefits=[ben], inputs={"monthly_volume": InputValue(D("10"), unit)}))


def test_volume_input_key_wins_over_volume_per_month():
    ben = worked_benefit(volume_per_month=D("1"), volume_input_key="monthly_volume")
    r = analyse(make_input(benefits=[ben], inputs={"monthly_volume": InputValue(D("2000"), "cases/month")}))
    assert next(s for s in r.scenarios if s.kind == "expected").metrics.run_rate_monthly_benefit == D("14000.00")


@pytest.mark.parametrize("adj,code", [
    (Adjustment("global", "cost_multiplier", D("0")), "value.out_of_range"),
    (Adjustment("global", "cost_multiplier", D("5.01")), "value.out_of_range"),
    (Adjustment("global", "cost_multiplier", D("-1")), "value.out_of_range"),
    (Adjustment("global", "delay_months", D("25")), "value.out_of_range"),
    (Adjustment("global", "delay_months", D("1.5")), "value.out_of_range"),
    (Adjustment("global", "ramp_extra_months", D("-1")), "value.out_of_range"),
    (Adjustment("global", "bogus", D("1")), "enum.invalid"),
    (Adjustment("benefit_item", "benefit_multiplier", D("1"), target_id="missing"), "scenario.target_missing"),
    (Adjustment("cost_item", "cost_multiplier", D("1"), target_id="b1"), "scenario.target_missing"),
    (Adjustment("cost_category", "benefit_multiplier", D("1"), target_key="licence"), "scenario.invalid_target"),
    (Adjustment("benefit_type", "cost_multiplier", D("1"), target_key="time_saving"), "scenario.invalid_target"),
    (Adjustment("cost_category", "cost_multiplier", D("1")), "scenario.invalid_target"),
])
def test_scenario_adjustment_errors(adj, code):
    assert code in codes(scenarios=[ScenarioSpec("worst", "Worst", (adj,))])


def test_expected_scenario_cannot_be_adjusted_and_kinds_cannot_repeat():
    assert "scenario.expected_adjusted" in codes(scenarios=[ScenarioSpec("expected", "Expected", (Adjustment("global", "cost_multiplier", D("1")),))])
    assert "scenario.duplicate_kind" in codes(scenarios=[ScenarioSpec("worst", "A"), ScenarioSpec("worst", "B")])


def test_count_limits():
    many = [fixed(id=f"c{i}") for i in range(201)]
    assert "limit.exceeded" in codes(costs=many)
    assert "limit.exceeded" in codes(benefits=[worked_benefit(id=f"b{i}") for i in range(201)])
    adj = tuple(Adjustment("global", "cost_multiplier", D("1")) for _ in range(51))
    assert "limit.exceeded" in codes(scenarios=[ScenarioSpec("worst", "W", adj)])
    assert "limit.exceeded" in codes(scenarios=[ScenarioSpec("custom", f"s{i}") for i in range(21)])


def test_result_totals_above_1e15_are_rejected():
    from app.finance.engine import ValueTooLargeError
    huge = CostItem(id="h", name="h", cost_type="recurring", frequency="monthly", amount=D("1000000000000"), start_month=1)
    with pytest.raises(ValueTooLargeError) as err:
        analyse(make_input(costs=[huge, *[CostItem(id=f"h{i}", name="h", cost_type="recurring", frequency="monthly", amount=D("1000000000000"), start_month=1) for i in range(30)]], benefits=[]))
    assert err.value.code == "value.too_large"


def test_duplicate_ids_rejected():
    assert "duplicate_id" in codes(costs=[fixed(), fixed()])


def test_engine_accepts_exact_boundary_values():
    c = fixed(amount=D("1000000000000"), annual_escalation_rate=D("1"), start_month=0)
    b = worked_benefit(realisation_rate=D("1"), ramp_months=36, quantity_saved_per_unit=D("1000000"), value_per_unit=D("1000000000"), volume_per_month=D("1000000000"))
    from app.finance.engine import ValueTooLargeError
    with pytest.raises(ValueTooLargeError):  # boundaries are valid input; the product simply exceeds the result cap
        analyse(make_input(costs=[c], benefits=[b]))
    analyse(make_input(costs=[c], benefits=[worked_benefit(realisation_rate=D("1"), ramp_months=36)]))
