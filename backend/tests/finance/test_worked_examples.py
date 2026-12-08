"""financial-model.md section 11 reproduced as automated tests (expected, worst, best, sensitivity, edge fixtures)."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.finance import ModelEmptyError, analyse
from app.finance.types import CostItem, InputValue
from tests.finance.helpers import D, make_input, scenario, worked_benefit, worked_costs

ROW = lambda s, t: s.cashflow[t]  # noqa: E731


@pytest.fixture(scope="module")
def result():
    return analyse(make_input())


# ---- 11.1 expected
def test_expected_totals(result):
    m = scenario(result, "expected").metrics
    assert m.initial_investment == D("120000.00")
    assert m.total_recurring_costs == D("144000.00")
    assert m.total_costs == D("264000.00")
    assert m.total_benefits == D("490000.00")
    assert m.net_benefit == D("226000.00")
    assert m.roi == D("0.856061")
    assert m.roi_display == "85.6%"
    assert m.run_rate_monthly_benefit == D("14000.00")
    assert m.capacity_benefits == D("0.00")
    assert m.npv is None


def test_expected_monthly_net_and_cumulative(result):
    s = scenario(result, "expected")
    assert [ROW(s, t).net for t in (1, 2, 3, 4, 36)] == [D("666.67"), D("5333.33"), D("10000.00"), D("10000.00"), D("10000.00")]
    assert ROW(s, 1).benefit == D("4666.67") and ROW(s, 2).benefit == D("9333.33") and ROW(s, 3).benefit == D("14000.00")
    assert [ROW(s, t).cumulative_net for t in (0, 1, 2, 3, 13, 14)] == [
        D("-120000.00"), D("-119333.33"), D("-114000.00"), D("-104000.00"), D("-4000.00"), D("6000.00")]
    assert ROW(s, 0).one_time_cost == D("120000.00") and ROW(s, 0).recurring_cost == D("0.00") and ROW(s, 0).benefit == D("0.00")
    assert len(s.cashflow) == 37


def test_expected_payback(result):
    m = scenario(result, "expected").metrics
    assert m.payback_status == "reached" and m.payback_months == D("13.40")


def test_expected_annual_summary(result):
    a = scenario(result, "expected").annual
    assert [(r.year, r.costs, r.benefits, r.net, r.cumulative) for r in a] == [
        (1, D("168000.00"), D("154000.00"), D("-14000.00"), D("-14000.00")),
        (2, D("48000.00"), D("168000.00"), D("120000.00"), D("106000.00")),
        (3, D("48000.00"), D("168000.00"), D("120000.00"), D("226000.00")),
    ]
    assert [r.months for r in a] == [12, 12, 12]


# ---- 11.2 worst
def test_worst(result):
    s = scenario(result, "worst")
    m = s.metrics
    assert m.run_rate_monthly_benefit == D("8400.00")
    assert [ROW(s, t).benefit for t in (1, 2, 3, 4, 5)] == [D("0.00"), D("0.00"), D("2800.00"), D("5600.00"), D("8400.00")]
    assert m.total_benefits == D("277200.00")
    assert m.initial_investment == D("144000.00") and m.total_recurring_costs == D("172800.00") and m.total_costs == D("316800.00")
    assert m.net_benefit == D("-39600.00")
    assert m.roi == D("-0.125000") and m.roi_display == "-12.5%"
    assert m.payback_status == "not_reached" and m.payback_months is None


# ---- 11.3 best
def test_best(result):
    s = scenario(result, "best")
    m = s.metrics
    assert m.run_rate_monthly_benefit == D("16800.00")
    assert m.total_benefits == D("588000.00")
    assert m.initial_investment == D("108000.00") and m.total_recurring_costs == D("129600.00") and m.total_costs == D("237600.00")
    assert m.net_benefit == D("350400.00")
    assert m.roi == D("1.474747")
    assert [ROW(s, t).net for t in (1, 2, 3)] == [D("2000.00"), D("7600.00"), D("13200.00")]
    assert ROW(s, 3).cumulative_net == D("-85200.00") and ROW(s, 9).cumulative_net == D("-6000.00") and ROW(s, 10).cumulative_net == D("7200.00")
    assert m.payback_status == "reached" and m.payback_months == D("9.45")


def test_scenario_ordering_holds(result):
    nets = [scenario(result, k).metrics.net_benefit for k in ("worst", "expected", "best")]
    assert nets == sorted(nets)
    assert "scenario.ordering" not in {w.code for w in result.warnings}


# ---- 11.4 sensitivity sample
def test_sensitivity_volume_swing_and_breakeven(result):
    row = next(r for r in result.sensitivity if r.parameter == "volume" and r.driver_id == "b1")
    assert row.low_value == D("1600") and row.high_value == D("2400") and row.base_value == D("2000")
    assert row.net_benefit_low == D("128000.00") and row.net_benefit_high == D("324000.00")
    assert row.net_benefit_high - row.net_benefit_low == D("196000.00")
    assert scenario(result, "expected").metrics.breakeven_benefit_multiplier == D("0.538776")  # 264,000 / 490,000


# ---- 11.5 edge fixtures
def test_a_benefit_only_scope():
    r = analyse(make_input(costs=[]))
    m = scenario(r, "expected").metrics
    assert r.analysis_scope == "benefit_only"
    assert m.roi is None and m.roi_display == "n/a" and m.payback_status == "immediate" and m.payback_months == D("0.00")
    assert m.total_costs == 0 and m.net_benefit == m.total_benefits == D("490000.00")
    assert "cost.none" in {w.code for w in r.warnings}


def test_b_cost_only_scope():
    r = analyse(make_input(benefits=[]))
    m = scenario(r, "expected").metrics
    assert r.analysis_scope == "cost_only"
    assert m.total_benefits == 0 and m.net_benefit == -m.total_costs == D("-264000.00")
    assert m.roi == D("-1.000000")
    assert m.roi_display == "N/A – No benefits modelled"
    assert m.payback_status == "no_benefit" and m.payback_months is None
    assert "benefit.none" in {w.code for w in r.warnings}


def test_b2_nothing_accepted_is_rejected():
    with pytest.raises(ModelEmptyError) as err:
        analyse(make_input(costs=[], benefits=[]))
    assert err.value.code == "model.empty" and err.value.http_status == 422


def test_c_run_rate_3000_never_pays_back():
    b = worked_benefit(volume_per_month=D("2000") * D("3000") / D("14000"))  # run rate 3,000 per month
    m = scenario(analyse(make_input(benefits=[b])), "expected").metrics
    assert m.run_rate_monthly_benefit == D("3000.00")
    assert m.net_benefit < 0 and m.payback_status == "not_reached"


def test_d_annual_licence_with_escalation():
    c = CostItem(id="l", name="Licence", cost_type="recurring", category="licence", amount=D("12000"), frequency="annual",
                 start_month=1, annual_escalation_rate=D("0.05"))
    s = scenario(analyse(make_input(costs=[c], benefits=[worked_benefit()])), "expected")
    assert [ROW(s, t).recurring_cost for t in (1, 12, 13, 24, 25)] == [D("1000.00"), D("1000.00"), D("1050.00"), D("1050.00"), D("1102.50")]
    assert ROW(s, 0).recurring_cost == D("0.00")


def test_e_variable_cost_llm_usage():
    c = CostItem(id="llm", name="LLM", cost_type="recurring", cost_method="volume_x_unit", category="llm_usage", unit_cost=D("0.35"),
                 volume_per_month=D("2000"), frequency="monthly", start_month=1)
    one = scenario(analyse(make_input(costs=[c])), "expected").metrics
    assert one.total_recurring_costs == D("25200.00")
    s = scenario(analyse(make_input(costs=[c])), "expected")
    assert ROW(s, 1).recurring_cost == D("700.00")

    from app.finance.types import Adjustment, ScenarioSpec
    up = ScenarioSpec("best", "Best", (Adjustment("global", "volume_multiplier", D("1.2")),))
    s2 = scenario(analyse(make_input(costs=[c], benefits=[], scenarios=[up])), "best")
    assert ROW(s2, 1).recurring_cost == D("840.00") and s2.metrics.total_recurring_costs == D("30240.00")


def test_f_variable_one_time_cost():
    c = CostItem(id="mig", name="Migration", cost_type="one_time", cost_method="volume_x_unit", category="data_preparation",
                 unit_cost=D("0.10"), quantity=D("50000"), start_month=0)
    m = scenario(analyse(make_input(costs=[c], benefits=[])), "expected").metrics
    assert m.initial_investment == D("5000.00") and m.total_costs == D("5000.00")


def test_shared_volume_input_flows_to_both_sides():
    """A variable cost and a benefit sharing volume_input_key move together when the input changes (section 4)."""
    cost = CostItem(id="llm", name="LLM", cost_type="recurring", cost_method="volume_x_unit", category="llm_usage", unit_cost=D("0.35"),
                    volume_input_key="monthly_volume", frequency="monthly", start_month=1)
    ben = worked_benefit(volume_per_month=None, volume_input_key="monthly_volume")
    for volume in ("2000", "4000"):
        inp = make_input(costs=[cost], benefits=[ben], inputs={"monthly_volume": InputValue(D(volume), "cases/month")})
        m = scenario(analyse(inp), "expected").metrics
        assert m.total_recurring_costs == D(volume) * D("0.35") * 36
        assert m.run_rate_monthly_benefit == D(volume) * D("7")


def test_engine_is_deterministic_and_hash_is_stable():
    a, b = analyse(make_input()), analyse(make_input())
    assert a == b and a.input_hash == b.input_hash and len(a.input_hash) == 64
    reordered = make_input(costs=list(reversed(worked_costs())))
    assert analyse(reordered).input_hash == a.input_hash
    assert analyse(make_input(horizon=24)).input_hash != a.input_hash
    assert a.engine_version == "1.0.0"
