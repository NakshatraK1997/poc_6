"""Analysis, validation and proposal-review endpoints (Stage 3 API); the engine itself is covered by tests/finance."""
from __future__ import annotations

import uuid

import pytest

from tests.agents.helpers import case_with_volume, make_case, rev, url

pytestmark = pytest.mark.db


def worked_example(client, cid):
    """financial-model.md section 11: 120,000 one-time, 4,000/month, benefit 2,000 x 15 min x 40/h x 0.7 with a 3-month ramp."""
    for body in (
        {"name": "Build", "cost_type": "one_time", "category": "development", "amount": "120000"},
        {"name": "Run", "cost_type": "recurring", "category": "support_maintenance", "amount": "4000", "frequency": "monthly", "start_month": 1},
    ):
        assert client.post(url(cid, "/cost-items"), json=body | {"expected_revision": rev(client, cid)}).status_code == 201
    r = client.post(url(cid, "/benefit-items"), json={"name": "Triage", "benefit_type": "time_saving", "calc_method": "time_x_rate", "volume_input_key": "monthly_volume",
                                                      "quantity_saved_per_unit": "15", "value_per_unit": "40", "realisation_rate": "0.7", "ramp_months": 3,
                                                      "expected_revision": rev(client, cid)})
    assert r.status_code == 201, r.text


def test_worked_example_through_the_api_matches_the_documented_figures(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    r = client.post(url(cid, "/analysis"), json={})
    assert r.status_code == 201, r.text
    a = r.json()
    by = {s["kind"]: s for s in a["scenarios"]}
    assert a["analysis_scope"] == "combined" and a["engine_version"] and len(a["input_hash"]) == 64 and a["stale"] is False
    exp = by["expected"]
    assert (exp["total_benefits"], exp["total_costs"], exp["net_benefit"], exp["roi"], exp["payback_months"], exp["payback_status"]) == \
           ("490000.00", "264000.00", "226000.00", "0.856061", "13.40", "reached")
    assert (by["worst"]["net_benefit"], by["worst"]["roi"], by["worst"]["payback_status"]) == ("-39600.00", "-0.125000", "not_reached")
    assert (by["best"]["net_benefit"], by["best"]["roi"], by["best"]["payback_months"]) == ("350400.00", "1.474747", "9.45")
    assert exp["annual_summary"][0] == {"year": 1, "months": 12, "costs": "168000.00", "benefits": "154000.00", "net": "-14000.00", "cumulative": "-14000.00"}
    assert a["config"]["horizon_months"] == 36 and a["warnings"] == [] and isinstance(exp["net_benefit"], str)  # money is a decimal string
    assert client.get(url(cid)).json()["status"] == "analysed"


def test_run_rate_summary_comes_from_the_stored_cash_flow(client):
    """Display figures for the dashboard (4,000/month running cost; 2,000 x 15 min x 40/h x 0.7 = 14,000/month benefit once ramped)."""
    case, _ = case_with_volume(client)
    worked_example(client, case["id"])
    a = client.post(url(case["id"], "/analysis"), json={}).json()
    rr = next(s for s in a["scenarios"] if s["kind"] == "expected")["run_rate"]
    assert (rr["monthly_operating_cost"], rr["annual_operating_cost"], rr["annual_savings"]) == ("4000.00", "48000.00", "168000.00")
    assert client.get(url(case["id"], "/analysis")).json()["scenarios"][0]["run_rate"]["basis"] == "last 12 months of the horizon"


def test_analysis_is_stored_current_stale_and_replaced(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    first = client.post(url(cid, "/analysis"), json={}).json()
    cur = client.get(url(cid, "/analysis")).json()
    assert cur["id"] == first["id"] and cur["is_current"] and not cur["stale"]
    assert client.get(url(cid)).json()["analysis_stale"] is False
    client.patch(url(cid), json={"title": "x", "expected_revision": rev(client, cid)})
    assert client.get(url(cid, "/analysis")).json()["stale"] is True and client.get(url(cid)).json()["analysis_stale"] is True
    second = client.post(url(cid, "/analysis"), json={}).json()
    assert second["id"] != first["id"] and not second["stale"]
    old = client.get(f"/api/analyses/{first['id']}").json()
    assert not old["is_current"] and old["stale"] and old["scenarios"][1]["net_benefit"] == "226000.00"  # history keeps the old result


def test_same_input_gives_same_hash(client):
    case, vol = case_with_volume(client)
    worked_example(client, case["id"])
    a = client.post(url(case["id"], "/analysis"), json={}).json()
    b = client.post(url(case["id"], "/analysis"), json={}).json()
    assert a["input_hash"] == b["input_hash"] and a["scenarios"][1]["net_benefit"] == b["scenarios"][1]["net_benefit"]


def test_cashflow_and_sensitivity_endpoints(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    a = client.post(url(cid, "/analysis"), json={}).json()
    rows = client.get(f"/api/analyses/{a['id']}/cashflow").json()["items"]
    assert len(rows) == 37 and rows[0]["period_index"] == 0 and rows[0]["cumulative_net"] == "-120000.00" and rows[14]["cumulative_net"] == "6000.00"
    allrows = client.get(f"/api/analyses/{a['id']}/cashflow?scenario=all").json()["items"]
    assert len(allrows) == 111 and {r["scenario"] for r in allrows} == {"worst", "expected", "best"}
    assert client.get(f"/api/analyses/{a['id']}/cashflow?scenario=nope").status_code == 404
    sens = client.get(f"/api/analyses/{a['id']}/sensitivity").json()["items"]
    assert sens and [s["rank"] for s in sens] == sorted(s["rank"] for s in sens) and sens[0]["rank"] == 1
    assert client.get("/api/analyses/00000000-0000-0000-0000-000000000000").status_code == 404


def test_empty_model_is_rejected_and_validation_errors_listed(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    r = client.post(url(cid, "/analysis"), json={})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "model.empty"
    assert client.get(url(cid, "/analysis")).status_code == 404
    client.post(url(cid, "/cost-items"), json={"name": "U", "cost_type": "recurring", "cost_method": "volume_x_unit", "category": "llm_usage", "unit_cost": "1",
                                               "volume_input_key": "nope", "frequency": "monthly", "start_month": 1, "expected_revision": rev(client, cid)})
    r = client.post(url(cid, "/analysis"), json={})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "validation_failed" and r.json()["detail"]["issues"][0]["code"] == "input.missing_key"


def test_analysis_respects_revision_and_locked_cases(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    r = client.post(url(cid, "/analysis"), json={"expected_revision": 1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    assert client.post(url(cid, "/analysis"), json={"expected_revision": rev(client, cid)}).status_code == 201
    assert client.post(url(cid, "/analysis"), json={}, headers={"If-Match": "1"}).status_code == 409
    client.delete(url(cid) + f"?expected_revision={rev(client, cid)}")
    assert client.post(url(cid, "/analysis"), json={}).status_code == 409  # archived


def test_analysis_does_not_change_the_revision(client):
    case, vol = case_with_volume(client)
    worked_example(client, case["id"])
    before = rev(client, case["id"])
    r = client.post(url(case["id"], "/analysis"), json={})
    assert rev(client, case["id"]) == before and r.headers["X-Case-Revision"] == str(before)


def test_proposed_and_rejected_rows_are_ignored_by_the_engine(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    extra = client.post(url(cid, "/benefit-items"), json={"name": "Extra", "benefit_type": "other", "calc_method": "fixed_monthly", "fixed_monthly_amount": "9999",
                                                          "expected_revision": rev(client, cid)}).json()
    client.post(url(cid, "/benefit-items/review"), json={"decisions": [{"id": extra["id"], "status": "rejected"}], "expected_revision": rev(client, cid)})
    assert client.post(url(cid, "/analysis"), json={}).json()["scenarios"][1]["total_benefits"] == "490000.00"


def test_custom_sensitivity_request_validation(client):
    case, vol = case_with_volume(client)
    cid = case["id"]
    worked_example(client, cid)
    assert client.post(url(cid, "/analysis"), json={"sensitivity": {"drivers": [{"driver_type": "cost_item", "parameter": "bogus"}]}}).status_code == 422
    r = client.post(url(cid, "/analysis"), json={"sensitivity": {"drivers": [{"driver_type": "cost_item", "driver_id": str(uuid.uuid4()), "parameter": "amount"}]}})
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["code"] == "sensitivity.invalid_driver"
    r = client.post(url(cid, "/analysis"), json={"sensitivity": {"low_rate": "0.5", "high_rate": "1.5"}})
    assert r.status_code == 201 and r.json()["config"]["sensitivity"]["low_rate"] == "0.5"


def test_validate_endpoint_reports_scope_errors_and_pending_proposals(client, fake_llm):
    from tests.agents.helpers import cost_out, post_run
    case, vol = case_with_volume(client)
    cid = case["id"]
    v = client.post(url(cid, "/validate"), json={}).json()
    assert v["ok"] is False and v["scope"] == "empty" and v["issues"][0]["code"] == "model.empty"
    fake_llm.script("cost_modeller", cost_out(vol["id"]))
    run = post_run(client, cid, "cost_modeller").json()
    client.post(f"/api/agent-runs/{run['id']}/apply", json={})
    v = client.post(url(cid, "/validate"), json={}).json()
    assert any(i["code"] == "proposal.pending" and i["severity"] == "warning" for i in v["issues"])
    worked_example(client, cid)
    v = client.post(url(cid, "/validate"), json={}).json()
    assert v["ok"] is True and v["scope"] == "combined" and v["summary"]["errors"] == 0 and v["summary"]["warnings"] >= 1
    assert client.post(url(str(uuid.uuid4()), "/validate"), json={}).status_code == 404


def test_idempotent_analysis_post(client):
    case, vol = case_with_volume(client)
    worked_example(client, case["id"])
    h = {"Idempotency-Key": "k1"}
    a = client.post(url(case["id"], "/analysis"), json={}, headers=h).json()
    b = client.post(url(case["id"], "/analysis"), json={}, headers=h).json()
    assert a["id"] == b["id"]
    assert len(client.get(url(case["id"], "/analysis")).json()["scenarios"]) == 3


def test_analysis_routes_need_the_api_key(client):
    assert client.post(url(str(uuid.uuid4()), "/analysis"), json={}, headers={"X-API-Key": "bad"}).status_code == 401
    assert client.get("/api/analyses/x", headers={"X-API-Key": "bad"}).status_code == 401


# ------------------------------------------------------------------ risks and scenarios review
def seeded_risk_run(client, fake_llm):
    from tests.agents.helpers import post_run
    from tests.agents.test_agent_runs import analysed_case, item_ids
    from tests.agents.helpers import risk_out
    case, vol, a = analysed_case(client, fake_llm)
    cid = case["id"]
    cost_id, ben_id = item_ids(client, cid)
    fake_llm.script("risk_sensitivity", risk_out(cost_id, ben_id))
    run = post_run(client, cid, "risk_sensitivity").json()
    assert client.post(f"/api/agent-runs/{run['id']}/apply", json={}).status_code == 200
    return cid, run["id"]


def test_risk_review_accept_reject_and_revision_control(client, fake_llm):
    cid, run_id = seeded_risk_run(client, fake_llm)
    risks = client.get(url(cid, "/risks")).json()["items"]
    assert client.get(url(cid, "/risks?status=accepted")).json()["items"] == []
    one = client.get(url(cid, f"/risks/{risks[0]['id']}")).json()
    assert one["agent_run_id"] == run_id and one["affected_driver_refs"] and one["status"] == "proposed"
    decisions = {"decisions": [{"id": risks[0]["id"], "status": "accepted"}, {"id": risks[1]["id"], "status": "rejected"}]}
    assert client.post(url(cid, "/risks/review"), json=decisions).status_code == 422  # expected_revision is required
    assert client.post(url(cid, "/risks/review"), json=decisions | {"expected_revision": 1}).status_code == 409
    before = rev(client, cid)
    r = client.post(url(cid, "/risks/review"), json=decisions | {"expected_revision": before})
    assert r.status_code == 200 and r.json()["revision"] == before + 1 and [i["status"] for i in r.json()["items"]] == ["accepted", "rejected"]
    assert client.get(url(cid, "/risks?status=accepted")).json()["items"][0]["id"] == risks[0]["id"]
    assert client.post(url(cid, "/risks/review"), json={"decisions": [{"id": str(uuid.uuid4()), "status": "accepted"}], "expected_revision": rev(client, cid)}).status_code == 422


def test_scenario_review_and_cross_case_isolation(client, fake_llm):
    cid, run_id = seeded_risk_run(client, fake_llm)
    ai = [s for s in client.get(url(cid, "/scenarios")).json()["items"] if s["source_type"] == "agent"]
    assert len(ai) == 2 and all(s["adjustments"] and s["agent_run_id"] == run_id for s in ai)
    other = make_case(client, title="other")
    assert client.get(url(other["id"], f"/scenarios/{ai[0]['id']}")).status_code == 404
    assert client.get(url(other["id"], f"/risks/{ai[0]['id']}")).status_code == 404
    r = client.post(url(other["id"], "/scenarios/review"), json={"decisions": [{"id": ai[0]["id"], "status": "accepted"}], "expected_revision": 1})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reference.cross_case"
    r = client.post(url(cid, "/scenarios/review"), json={"decisions": [{"id": ai[0]["id"], "status": "accepted"}], "expected_revision": rev(client, cid)})
    assert r.status_code == 200 and r.json()["items"][0]["status"] == "accepted"
    # a user rejecting the cost item an adjustment targets makes accepting that scenario fail validation (no silent bad state)
