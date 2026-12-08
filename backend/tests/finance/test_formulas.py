"""Every formula of financial-model.md, one behaviour per test."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from app.finance import analyse
from app.finance.series import benefit_series, cost_series
from app.finance.types import Adjustment, BenefitItem, CostItem, ScenarioSpec
from tests.finance.helpers import D, make_input, scenario, worked_benefit, worked_costs


def cost(**o) -> CostItem:
    return CostItem(**({"id": "c", "name": "c", "cost_type": "recurring", "category": "other", "amount": D("1200"), "frequency": "monthly", "start_month": 1} | o))


def expected(costs=None, benefits=None, scenarios=(), **kw):
    return scenario(analyse(make_input(costs=costs, benefits=benefits, scenarios=scenarios, **kw)), "expected")


# ------------------------------------------------------------------ costs
def test_one_time_fixed_cost_lands_in_its_month():
    ot, rec = cost_series(cost(cost_type="one_time", frequency=None, start_month=5, amount=D("700")), 12)
    assert ot[5] == 700 and sum(ot) == 700 and sum(rec) == 0


def test_one_time_cost_after_horizon_is_excluded_with_warning():
    c = cost(cost_type="one_time", frequency=None, start_month=40, amount=D("700"))
    r = analyse(make_input(costs=[c, *worked_costs()]))
    assert scenario(r, "expected").metrics.initial_investment == D("120000.00")
    assert "cost.after_horizon" in {w.code for w in r.warnings}


@pytest.mark.parametrize("freq,monthly", [("monthly", "1200"), ("quarterly", "400"), ("annual", "100")])
def test_recurring_fixed_cost_accrues_evenly(freq, monthly):
    _, rec = cost_series(cost(frequency=freq), 12)
    assert rec[0] == 0 and all(v == D(monthly) for v in rec[1:])


def test_recurring_cost_start_and_end_window():
    _, rec = cost_series(cost(start_month=3, end_month=5), 12)
    assert [t for t, v in enumerate(rec) if v] == [3, 4, 5]


def test_recurring_cost_with_start_zero_begins_in_month_one():
    _, rec = cost_series(cost(start_month=0), 6)
    assert rec[0] == 0 and rec[1] == 1200


def test_escalation_steps_on_item_anniversary_not_calendar_year():
    _, rec = cost_series(cost(start_month=7, annual_escalation_rate=D("0.10")), 36)
    assert rec[7] == 1200 and rec[18] == 1200 and rec[19] == D("1320") and rec[30] == D("1320") and rec[31] == D("1452")


def test_variable_recurring_cost_is_volume_times_unit_cost():
    _, rec = cost_series(cost(cost_method="volume_x_unit", amount=None, unit_cost=D("0.25"), volume_per_month=D("1000")), 3)
    assert rec[1:] == [D("250")] * 3


def test_variable_cost_adoption_ramp_is_linear_then_flat():
    _, rec = cost_series(cost(cost_method="volume_x_unit", amount=None, unit_cost=D("1"), volume_per_month=D("300"), volume_ramp_months=3), 5)
    assert rec[1:] == [D("100"), D("200"), D("300"), D("300"), D("300")]


def test_variable_cost_ramp_starts_at_item_start():
    _, rec = cost_series(cost(cost_method="volume_x_unit", amount=None, unit_cost=D("1"), volume_per_month=D("300"), volume_ramp_months=2, start_month=4), 6)
    assert rec[4:] == [D("150"), D("300"), D("300")]


def test_variable_one_time_cost_is_quantity_times_unit_cost():
    ot, _ = cost_series(cost(cost_type="one_time", frequency=None, cost_method="volume_x_unit", amount=None, unit_cost=D("0.10"), quantity=D("50000"), start_month=2), 6)
    assert ot[2] == D("5000")


# ------------------------------------------------------------------ benefits
def b(**o) -> BenefitItem:
    return worked_benefit(**({"ramp_months": 0} | o))


def test_time_x_rate_formula():
    assert benefit_series(b(), 3)[1] == D("14000")  # 2000 * (15/60) * 40 * 0.7


def test_unit_saving_formula():
    item = b(calc_method="unit_saving", volume_per_month=D("500"), quantity_saved_per_unit=D("0.2"), value_per_unit=D("12"), realisation_rate=D("0.5"))
    assert benefit_series(item, 2)[1] == D("600")  # 500 * 0.2 * 12 * 0.5


def test_fixed_monthly_formula():
    item = b(calc_method="fixed_monthly", volume_per_month=None, quantity_saved_per_unit=None, value_per_unit=None, fixed_monthly_amount=D("1000"), realisation_rate=D("0.9"))
    assert benefit_series(item, 2)[1] == D("900")


def test_benefit_ramp_window_and_month_zero():
    s = benefit_series(b(ramp_months=4, start_month=3, end_month=8), 12)
    full = D("14000")
    assert s[0] == 0 and s[1] == 0 and s[2] == 0
    assert s[3] == full / 4 and s[4] == full / 2 and s[5] == full * 3 / 4 and s[6] == full and s[8] == full and s[9] == 0


def test_ramp_longer_than_horizon_never_reaches_run_rate_and_warns():
    r = analyse(make_input(benefits=[b(ramp_months=30)], horizon=12))
    s = scenario(r, "expected")
    assert s.cashflow[12].benefit == D("14000") * 12 / 30
    assert "ramp.longer_than_horizon" in {w.code for w in r.warnings}  # 30-month ramp on a 12-month horizon
    assert "ramp.longer_than_horizon" not in {w.code for w in analyse(make_input(benefits=[b(ramp_months=36)], horizon=36)).warnings}


def test_capacity_benefits_are_excluded_from_roi_and_payback():
    capacity = b(id="cap", name="Freed time", include_in_roi=False)
    r = analyse(make_input(benefits=[b(), capacity]))
    m = scenario(r, "expected").metrics
    assert m.capacity_benefits == D("504000.00") and m.total_benefits == D("504000.00")  # same item twice: one in ROI, one capacity
    only = analyse(make_input(benefits=[capacity]))
    assert only.analysis_scope == "cost_only"
    om = scenario(only, "expected").metrics
    assert om.total_benefits == 0 and om.capacity_benefits == D("504000.00") and om.payback_status == "no_benefit"
    assert "benefit.capacity_only" in {w.code for w in only.warnings}
    assert scenario(only, "expected").cashflow[1].capacity_benefit == D("14000.00")


def test_benefit_starting_after_month_12_warns():
    r = analyse(make_input(benefits=[b(start_month=13)]))
    assert "benefit.starts_late" in {w.code for w in r.warnings}


# ------------------------------------------------------------------ net, ROI, payback, NPV
def test_roi_is_net_over_total_costs():
    m = expected(costs=[cost(amount=D("1000"))], benefits=[b(fixed_monthly_amount=None, volume_per_month=D("100"), quantity_saved_per_unit=D("60"), value_per_unit=D("1"), realisation_rate=D("1"))], horizon=12).metrics
    # benefit 100*60/60*1 = 100/month -> 1200; cost 1000/month -> 12000
    assert m.total_benefits == D("1200.00") and m.total_costs == D("12000.00") and m.net_benefit == D("-10800.00") and m.roi == D("-0.900000")


def test_payback_immediate_when_no_upfront_outlay():
    m = expected(costs=[cost(amount=D("1200"))]).metrics
    assert m.payback_status == "immediate" and m.payback_months == 0  # benefit starts month 1 at 14000/month, cost 1200/month; S(0)=0


def test_payback_interpolates_inside_the_crossing_month():
    # outlay 1000 at t=0, +300 per month: S(3)=-100, S(4)=+200 -> 3 + 100/300
    c = cost(cost_type="one_time", frequency=None, start_month=0, amount=D("1000"))
    ben = b(calc_method="fixed_monthly", fixed_monthly_amount=D("300"), realisation_rate=D("1"), volume_per_month=None, quantity_saved_per_unit=None, value_per_unit=None)
    m = expected(costs=[c], benefits=[ben]).metrics
    assert m.payback_status == "reached" and m.payback_months == D("3.33")


def test_payback_exactly_at_month_end():
    c = cost(cost_type="one_time", frequency=None, start_month=0, amount=D("900"))
    ben = b(calc_method="fixed_monthly", fixed_monthly_amount=D("300"), realisation_rate=D("1"), volume_per_month=None, quantity_saved_per_unit=None, value_per_unit=None)
    assert expected(costs=[c], benefits=[ben]).metrics.payback_months == D("3.00")


def test_payback_not_sustained_warning():
    late = cost(id="late", name="Late spend", cost_type="one_time", frequency=None, start_month=20, amount=D("500000"))
    r = analyse(make_input(costs=[*worked_costs(), late]))
    m = scenario(r, "expected").metrics
    assert m.payback_status == "reached" and m.payback_months == D("13.40")  # first crossing is reported
    assert "payback.not_sustained" in {w.code for w in r.warnings}


def test_positive_net_benefit_always_has_payback_within_horizon():
    m = expected().metrics
    assert m.net_benefit > 0 and m.payback_status in {"reached", "immediate"}


def test_npv_with_zero_discount_equals_net_benefit():
    m = expected(discount=D("0")).metrics
    assert m.npv == m.net_benefit == D("226000.00")


def test_npv_matches_hand_calculation():
    # 12 months, outlay 1000 at t=0, +100 per month from month 1; annual rate chosen so the monthly rate is exactly 1%
    annual = (D("1.01") ** 12) - 1
    c = cost(cost_type="one_time", frequency=None, start_month=0, amount=D("1000"))
    ben = b(calc_method="fixed_monthly", fixed_monthly_amount=D("100"), realisation_rate=D("1"), volume_per_month=None, quantity_saved_per_unit=None, value_per_unit=None)
    m = expected(costs=[c], benefits=[ben], horizon=12, discount=annual).metrics
    hand = -1000 + sum(100 / (D("1.01") ** t) for t in range(1, 13))
    assert abs(m.npv - hand) <= D("0.01")


def test_npv_absent_without_discount_rate_and_high_rate_warns():
    assert expected().metrics.npv is None
    assert "discount_rate.high" in {w.code for w in analyse(make_input(discount=D("0.6"))).warnings}


def test_partial_last_year_is_labelled_with_its_month_count():
    s = expected(horizon=18)
    assert [(r.year, r.months) for r in s.annual] == [(1, 12), (2, 6)]
    assert s.annual[-1].cumulative == s.metrics.net_benefit


def test_rounding_only_at_output_and_totals_are_authoritative():
    s = expected()
    rounded_net_sum = sum(r.net for r in s.cashflow)
    assert abs(rounded_net_sum - s.metrics.net_benefit) <= D("0.37")  # at most cents of drift over 37 rows
    assert all(r.cumulative_net.as_tuple().exponent == -2 for r in s.cashflow)


def test_no_float_in_any_output():
    r = analyse(make_input(discount=D("0.1")))
    for s in r.scenarios:
        for v in vars(s.metrics).values():
            assert not isinstance(v, float)
        for row in s.cashflow:
            assert all(not isinstance(v, float) for v in vars(row).values())


# ------------------------------------------------------------------ scenarios
def spec(kind, *adj):
    return ScenarioSpec(kind, kind.title(), tuple(adj))


def test_volume_multiplier_applies_to_costs_and_benefits_together():
    var = cost(id="v", cost_method="volume_x_unit", amount=None, unit_cost=D("1"), volume_per_month=D("1000"))
    base = expected(costs=[var], benefits=[b()]).metrics
    up = scenario(analyse(make_input(costs=[var], benefits=[b()], scenarios=[spec("best", Adjustment("global", "volume_multiplier", D("1.5")))])), "best").metrics
    assert up.total_benefits == base.total_benefits * D("1.5")
    assert up.total_recurring_costs == base.total_recurring_costs * D("1.5")


def test_volume_multiplier_leaves_fixed_costs_alone():
    base = expected(costs=[cost()], benefits=[b()]).metrics
    up = scenario(analyse(make_input(costs=[cost()], benefits=[b()], scenarios=[spec("best", Adjustment("global", "volume_multiplier", D("2")))])), "best").metrics
    assert up.total_costs == base.total_costs and up.total_benefits == base.total_benefits * 2


def test_one_time_variable_cost_scales_with_volume_multiplier():
    c = cost(cost_type="one_time", frequency=None, cost_method="volume_x_unit", amount=None, unit_cost=D("0.1"), quantity=D("1000"), start_month=0)
    up = scenario(analyse(make_input(costs=[c], benefits=[], scenarios=[spec("best", Adjustment("global", "volume_multiplier", D("1.2")))])), "best").metrics
    assert up.initial_investment == D("120.00")


def test_cost_multiplier_targets_category_and_item():
    cs = [cost(id="a", category="licence", amount=D("100")), cost(id="b", category="personnel", amount=D("100"))]
    out = scenario(analyse(make_input(costs=cs, benefits=[b()], horizon=12, scenarios=[spec("worst", Adjustment("cost_category", "cost_multiplier", D("2"), target_key="licence"))])), "worst")
    assert out.cashflow[1].recurring_cost == D("300.00")
    out = scenario(analyse(make_input(costs=cs, benefits=[b()], horizon=12, scenarios=[spec("worst", Adjustment("cost_item", "cost_multiplier", D("3"), target_id="b"))])), "worst")
    assert out.cashflow[1].recurring_cost == D("400.00")


def test_one_time_and_recurring_multipliers_only_touch_their_class():
    inp = make_input(scenarios=[spec("worst", Adjustment("global", "one_time_cost_multiplier", D("2")), Adjustment("global", "recurring_cost_multiplier", D("0.5")))])
    m = scenario(analyse(inp), "worst").metrics
    assert m.initial_investment == D("240000.00") and m.total_recurring_costs == D("72000.00")


def test_multipliers_of_same_parameter_compound_and_delays_add():
    adj = (Adjustment("global", "benefit_multiplier", D("0.5")), Adjustment("benefit_type", "benefit_multiplier", D("0.5"), target_key="time_saving"),
           Adjustment("global", "delay_months", D(1)), Adjustment("benefit_item", "delay_months", D(2), target_id="b1"),
           Adjustment("global", "ramp_extra_months", D(1)))
    s = scenario(analyse(make_input(scenarios=[spec("worst", *adj)])), "worst")
    # start 1+3=4, ramp 3+1=4, factor 0.25: first month = 14000*0.25/4
    assert s.cashflow[3].benefit == 0 and s.cashflow[4].benefit == D("875.00") and s.cashflow[7].benefit == D("3500.00")


def test_realisation_multiplier_is_capped_at_one_with_warning():
    r = analyse(make_input(scenarios=[spec("best", Adjustment("global", "realisation_multiplier", D("2")))]))  # 0.7 * 2 -> capped to 1
    assert scenario(r, "best").metrics.run_rate_monthly_benefit == D("20000.00")
    assert "realisation.capped" in {w.code for w in r.warnings}


def test_costs_are_never_delayed_by_delay_months():
    s = scenario(analyse(make_input(scenarios=[spec("worst", Adjustment("global", "delay_months", D(6)))])), "worst")
    assert s.cashflow[0].one_time_cost == D("120000.00") and s.cashflow[1].recurring_cost == D("4000.00") and s.cashflow[6].benefit == 0


def test_delay_beyond_horizon_gives_zero_benefit_but_a_result():
    s = scenario(analyse(make_input(horizon=12, scenarios=[spec("worst", Adjustment("global", "delay_months", D(24)))])), "worst")
    assert s.metrics.total_benefits == 0 and s.metrics.payback_status == "no_benefit" and s.metrics.net_benefit < 0


def test_expected_scenario_is_identity_and_always_present():
    r = analyse(make_input(scenarios=[]))
    assert [s.kind for s in r.scenarios] == ["expected"]
    assert scenario(r, "expected").metrics.net_benefit == D("226000.00")


def test_ordering_violation_raises_warning_not_error():
    r = analyse(make_input(scenarios=[spec("worst", Adjustment("global", "benefit_multiplier", D("2"))), spec("expected"), spec("best", Adjustment("global", "benefit_multiplier", D("0.5")))]))
    assert "scenario.ordering" in {w.code for w in r.warnings}


def test_custom_scenarios_are_evaluated():
    r = analyse(make_input(scenarios=[spec("expected"), ScenarioSpec("custom", "Pilot only", (Adjustment("global", "volume_multiplier", D("0.5")),))]))
    assert [s.name for s in r.scenarios] == ["Expected", "Pilot only"]


# ------------------------------------------------------------------ sensitivity
def test_sensitivity_ranks_by_swing_and_computes_low_high_outcomes():
    r = analyse(make_input())
    ranks = [x.rank for x in r.sensitivity]
    assert ranks == list(range(1, len(ranks) + 1))
    swings = [abs(x.net_benefit_high - x.net_benefit_low) for x in r.sensitivity]
    assert swings == sorted(swings, reverse=True)
    vol = next(x for x in r.sensitivity if x.parameter == "volume")
    assert vol.roi_low == D("0.484848") and vol.roi_high == D("1.227273") and vol.payback_low == D("18.22")  # volume x 0.8: S(18) = -1,600, net 7,200 -> 18 + 1,600/7,200


def test_sensitivity_realisation_is_capped_at_one():
    r = analyse(make_input(benefits=[worked_benefit(realisation_rate=D("0.95"))]))
    row = next(x for x in r.sensitivity if x.parameter == "realisation_rate")
    assert row.high_value == D("1.000000") and row.low_value == D("0.760000")


def test_sensitivity_uses_item_uncertainty_multipliers_when_set():
    r = analyse(make_input(benefits=[worked_benefit(uncertainty_low_rate=D("0.5"), uncertainty_high_rate=D("2"))]))
    row = next(x for x in r.sensitivity if x.parameter == "volume")
    assert row.low_value == D("1000.000000") and row.high_value == D("4000.000000")


def test_sensitivity_delay_driver_low_zero_high_three():
    r = analyse(make_input())
    row = next(x for x in r.sensitivity if x.driver_type == "global")
    base = scenario(r, "expected").metrics
    assert row.parameter == "delay_months" and row.net_benefit_low == base.net_benefit and row.net_benefit_high < base.net_benefit
    assert (row.low_value, row.high_value) == (0, 3)


def test_default_drivers_skip_items_under_five_percent_of_totals():
    tiny = cost(id="tiny", name="Tiny", amount=D("1"))
    r = analyse(make_input(costs=[*worked_costs(), tiny]))
    assert "tiny" not in {x.driver_id for x in r.sensitivity}


def test_explicit_drivers_and_invalid_driver_rejected():
    from app.finance import EngineValidationError
    from app.finance.types import DriverSpec, SensitivityConfig
    ok = analyse(make_input(sensitivity=SensitivityConfig(drivers=(DriverSpec("benefit_item", "value_per_unit", "b1"),), low_rate=D("0.5"), high_rate=D("1.5"))))
    assert len(ok.sensitivity) == 1 and ok.sensitivity[0].low_value == D("20.000000")
    for bad in (DriverSpec("benefit_item", "volume", "nope"), DriverSpec("cost_item", "unit_cost", "c1"), DriverSpec("global", "amount")):
        with pytest.raises(EngineValidationError) as err:
            analyse(make_input(sensitivity=SensitivityConfig(drivers=(bad,))))
        assert err.value.issues[0].code == "sensitivity.invalid_driver"


def test_dominant_item_warning():
    big, small = worked_benefit(id="big"), worked_benefit(id="small", volume_per_month=D("50"))
    assert "benefit.dominant_item" in {w.code for w in analyse(make_input(benefits=[big, small])).warnings}
    assert "benefit.dominant_item" not in {w.code for w in analyse(make_input(benefits=[big])).warnings}


def test_minutes_per_unit_warning():
    assert "benefit.minutes_per_unit_high" in {w.code for w in analyse(make_input(benefits=[worked_benefit(quantity_saved_per_unit=D("1500"))])).warnings}


def test_performance_200_costs_200_benefits_60_months_under_one_second():
    import time
    costs = [cost(id=f"c{i}", amount=D(100 + i), cost_type="recurring") for i in range(200)]
    bens = [worked_benefit(id=f"b{i}", volume_per_month=D(1000 + i)) for i in range(200)]
    start = time.perf_counter()
    r = analyse(make_input(costs=costs, benefits=bens, horizon=60))
    elapsed = time.perf_counter() - start
    assert len(r.scenarios) == 3 and elapsed < 1.0, f"{elapsed:.2f}s"
