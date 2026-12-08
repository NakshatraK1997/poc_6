"""Requirement 3: the Decimal engine handles every modelling feature, and the Excel workbook reproduces it for a feature-rich case.

Formulas of the engine are NOT changed by the final stage; these tests only exercise them end to end (API -> engine -> report -> workbook).
"""
from __future__ import annotations

import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from tests.api.helpers import benefit, fixed_cost, make_case, variable_cost, volume_input
from tests.final.xl_eval import XlErr, evaluate

pytestmark = pytest.mark.db


def _rev(client, cid):
    return client.get(f"/api/business-cases/{cid}").json()["revision"]


def _post(client, cid, path, body):
    r = client.post(f"/api/business-cases/{cid}/{path}", json=body | {"expected_revision": _rev(client, cid)})
    assert r.status_code == 201, r.text
    return r.json()


def rich_case(client, db_engine):
    case = make_case(client, horizon_months=36, discount_rate_annual="0.10")
    cid = case["id"]
    _post(client, cid, "inputs", volume_input(0))
    # one-time fixed, one-time variable (quantity x unit), recurring fixed quarterly with escalation, recurring variable with ramp (AI tokens), annual cost with an end month
    _post(client, cid, "cost-items", {"name": "Build", "cost_type": "one_time", "category": "development", "amount": "120000", "start_month": 0, "confidence": "medium", "evidence_type": "user_provided"})
    _post(client, cid, "cost-items", {"name": "Data labelling", "cost_type": "one_time", "cost_method": "volume_x_unit", "category": "data_preparation", "unit_cost": "2.5000",
                                     "unit_label": "doc", "quantity": "4000", "start_month": 2, "confidence": "low", "evidence_type": "ai_inferred"})
    _post(client, cid, "cost-items", fixed_cost(0, name="Cloud hosting", frequency="quarterly", amount="9000", annual_escalation_rate="0.05", start_month=3))
    _post(client, cid, "cost-items", variable_cost(0, name="LLM tokens", unit_cost="0.0350", volume_ramp_months=4, start_month=1))
    _post(client, cid, "cost-items", fixed_cost(0, name="Annual audit", frequency="annual", amount="12000", start_month=6, end_month=30, annual_escalation_rate="0"))
    # time x rate with ramp, unit saving (error reduction), fixed monthly revenue as capacity-only benefit, late-starting benefit
    _post(client, cid, "benefit-items", benefit(0, name="Triage time", ramp_months=3))
    _post(client, cid, "benefit-items", benefit(0, name="Error rework avoided", benefit_type="error_reduction", calc_method="unit_saving", quantity_saved_per_unit="0.04",
                                              value_per_unit="55", realisation_rate="0.6", ramp_months=2, start_month=4))
    _post(client, cid, "benefit-items", benefit(0, name="Upsell revenue", benefit_type="revenue_uplift", calc_method="fixed_monthly", volume_input_key=None, quantity_saved_per_unit=None,
                                              value_per_unit=None, fixed_monthly_amount="1500", realisation_rate="0.5", include_in_roi=False, start_month=6, ramp_months=0))
    # scenarios: worst = benefits x0.6 + costs x1.2 + 2 months delay + extra ramp; best = benefits x1.15 and costs x0.9 on the recurring costs
    with db_engine.begin() as c:
        for kind, name, adjustments in (
            ("worst", "Worst", [("global", "benefit_multiplier", "0.6"), ("global", "cost_multiplier", "1.2"), ("global", "delay_months", "2"), ("global", "ramp_extra_months", "1"),
                                ("global", "volume_multiplier", "0.9")]),
            ("best", "Best", [("global", "benefit_multiplier", "1.15"), ("global", "recurring_cost_multiplier", "0.9"), ("global", "realisation_multiplier", "1.2")]),
        ):
            sid = c.execute(text("select id from poc6.scenarios where case_id = :c and kind = :k"), {"c": cid, "k": kind}).scalar()  # created with the case
            c.execute(text("delete from poc6.scenario_adjustments where scenario_id = :s"), {"s": sid})
            for target, param, value in adjustments:
                c.execute(text("insert into poc6.scenario_adjustments (scenario_id, target_type, parameter, value) values (:s,:t,:p,:v)"), {"s": sid, "t": target, "p": param, "v": value})
    return cid


def _analyse(client, cid):
    r = client.post(f"/api/business-cases/{cid}/analysis", json={"expected_revision": _rev(client, cid)})
    assert r.status_code == 201, r.text
    return r.json()


def test_engine_covers_the_required_modelling_features(client, db_engine):
    cid = rich_case(client, db_engine)
    a = _analyse(client, cid)
    results = {s["kind"]: s for s in client.get(f"/api/business-cases/{cid}/analysis").json()["scenarios"]}
    assert {"worst", "expected", "best"} <= set(results)
    ex = results["expected"]
    assert Decimal(ex["initial_investment"]) == Decimal("130000.00")  # 120,000 build + 4,000 docs x 2.50 labelling: one-time costs, fixed and variable
    assert Decimal(ex["total_recurring_costs"]) > 0 and Decimal(ex["total_costs"]) == Decimal(ex["initial_investment"]) + Decimal(ex["total_recurring_costs"])
    assert Decimal(ex["capacity_benefits"]) > 0  # revenue upside kept out of ROI
    assert ex["npv"] is not None and ex["payback_status"] in ("reached", "not_reached")
    worst, best = results["worst"], results["best"]
    assert Decimal(worst["net_benefit"]) <= Decimal(ex["net_benefit"]) <= Decimal(best["net_benefit"])
    sens = client.get(f"/api/analyses/{a['id']}/sensitivity").json()
    assert len(sens["items"]) >= 3 and sens["items"][0]["rank"] == 1


def test_ai_token_cost_is_a_volume_driven_variable_cost_with_ramp_up(client, db_engine):
    cid = rich_case(client, db_engine)
    a = _analyse(client, cid)
    flow = client.get(f"/api/analyses/{a['id']}/cashflow", params={"scenario": "expected"}).json()
    rows = flow["items"] if isinstance(flow, dict) else flow
    # recurring cost month 1 includes 1/4 of the token cost (4-month linear ramp), month 4 the full 2000 cases x 0.035 = 70
    by_t = {r["period_index"]: Decimal(r["recurring_cost"]) for r in rows}
    assert by_t[1] == Decimal("17.50") and by_t[2] == Decimal("35.00")  # hosting only starts in month 3, so months 1-2 are tokens only
    assert by_t[4] >= Decimal("70.00")  # ramp complete (plus the hosting cost from month 3)


def test_benefit_ramp_up_and_capture_rate_shape_the_series(client, db_engine):
    cid = rich_case(client, db_engine)
    a = _analyse(client, cid)
    rows = client.get(f"/api/analyses/{a['id']}/cashflow", params={"scenario": "expected"}).json()
    rows = rows["items"] if isinstance(rows, dict) else rows
    ben = {r["period_index"]: Decimal(r["benefit"]) for r in rows}
    full = Decimal("2000") * Decimal("15") * Decimal("40") / 60 * Decimal("0.7")  # triage benefit at full rate
    assert ben[1] == (full / 3).quantize(Decimal("0.01")) and ben[3] >= full  # 3-month ramp
    assert all(ben[t] <= ben[t + 1] + Decimal("0.01") or t > 12 for t in range(1, 10))


def test_workbook_reproduces_a_feature_rich_case_exactly(client, db_engine):
    cid = rich_case(client, db_engine)
    _analyse(client, cid)
    r = client.post(f"/api/business-cases/{cid}/reports", json={"formats": ["xlsx"], "include_narrative": False})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "draft", rep
    wb = load_workbook(io.BytesIO(client.get(f"/api/reports/{rep['id']}/download", params={"format": "xlsx"}).content))
    book = evaluate(wb)
    ws = wb["Reconciliation"]
    n = 0
    for row in range(8, ws.max_row + 1):
        if ws.cell(row, 1).value in (None, "Overall"):
            continue
        py, xl = ws.cell(row, 3).value, book.value("Reconciliation", f"D{row}")
        assert not isinstance(xl, XlErr), (ws.cell(row, 1).value, ws.cell(row, 2).value)
        measure = ws.cell(row, 2).value
        if isinstance(py, (int, float)):
            assert abs(float(xl) - py) <= (1e-6 if measure == "ROI" else 0.0101), (ws.cell(row, 1).value, measure, py, xl)
        else:
            assert xl == py, (measure, py, xl)
        n += 1
    assert n == 27 and book.value("Reconciliation", f"B{ws.max_row}") == "ALL RECONCILED"
    npv_py = next(ws.cell(r_, 3).value for r_ in range(8, ws.max_row) if ws.cell(r_, 1).value == "Expected" and ws.cell(r_, 2).value == "NPV")
    assert isinstance(npv_py, float)  # NPV exists because the case has a discount rate, and the workbook reproduces it
    # the workbook is delivered with the sensitivity sheet marked as stored engine output
    assert wb["Sensitivity"]["A5"].value is not None
