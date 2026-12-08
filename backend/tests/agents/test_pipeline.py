"""Agent orchestration: order, checkpoints, scope gating, failures, persistence and resumption, cancel, concurrency."""
from __future__ import annotations

import time

import pytest
from sqlalchemy import text

from app.services.llm import LLMUnavailableError, ProviderError
from tests.agents.conftest import snapshot_of
from tests.agents.helpers import (
    accept_all, benefit_out, builder_out, case_with_volume, cost_out, rev, risk_out, scoper_out, url,
)

pytestmark = pytest.mark.db


def pipe(client, pid):
    return client.get(f"/api/pipeline-runs/{pid}").json()


def start(client, cid, **body):
    r = client.post(url(cid, "/pipeline-runs"), json={"expected_revision": rev(client, cid)} | body)
    assert r.status_code == 202, r.text
    assert r.headers["Location"] == f"/api/pipeline-runs/{r.json()['id']}"
    return r.json()["id"]


def resume(client, pid, **body):
    r = client.post(f"/api/pipeline-runs/{pid}/resume", json=body)
    assert r.status_code == 202, r.text
    return pipe(client, pid)


def risk_reply(user):
    m = snapshot_of(user)["model"]
    cost = next(c["id"] for c in m["cost_items"] if c["name"] == "Implementation")
    return risk_out(cost, m["benefit_items"][0]["id"])


def script_all(fake, vol_id):
    fake.script("scoper", scoper_out()).script("cost_modeller", cost_out(vol_id)).script("benefit_modeller", benefit_out())
    fake.script("risk_sensitivity", risk_reply).script("output_builder", builder_out)


def agents_called(fake):
    return [a for a, _, _ in fake.calls]


def statuses(p):
    return {a["agent"]: a["status"] for a in p["agents"]}


def db_all(db_engine, sql, **p):
    with db_engine.begin() as c:
        return c.execute(text(sql), p).all()


# ------------------------------------------------------------------ the complete workflow
@pytest.mark.parametrize("parallel", [True, False])
def test_full_workflow_with_all_human_checkpoints(client, fake_llm, db_engine, parallel):
    client.app_.state.settings.agent_parallel = parallel
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid)

    # 1. Scoper runs, then the pipeline pauses for scope review; nothing else has run and no case field changed
    p = pipe(client, pid)
    assert (p["status"], p["awaiting"]) == ("awaiting_review", "scope_review") and agents_called(fake_llm) == ["scoper"]
    assert client.get(url(cid)).json()["scope_summary"] is None
    assert p["plan"] == ["scoper", "modellers", "analysis", "risk_sensitivity", "scenario_analysis", "output_builder"]

    # 2. Resume confirms the scope, runs Cost + Benefit Modeller and pauses for item review
    p = resume(client, pid)
    assert (p["status"], p["awaiting"]) == ("awaiting_review", "item_review")
    case_now = client.get(url(cid)).json()
    assert case_now["scope_summary"] == "Invoice intake and routing only." and case_now["status"] == "scoped"
    assert sorted(agents_called(fake_llm)[1:]) == ["benefit_modeller", "cost_modeller"]
    if not parallel:
        assert agents_called(fake_llm)[1:] == ["cost_modeller", "benefit_modeller"]
    costs = client.get(url(cid, "/cost-items")).json()["items"]
    assert len(costs) == 3 and {c["status"] for c in costs} == {"proposed"}  # never accepted automatically
    assert client.get(url(cid, "/analysis")).status_code == 404  # engine has not run: no accepted inputs yet

    # 3. The human accepts; resume runs the engine, then the Risk agent, and pauses for risk review
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    p = resume(client, pid)
    assert (p["status"], p["awaiting"]) == ("awaiting_review", "risk_review")
    order = agents_called(fake_llm)
    assert order.index("risk_sensitivity") > max(order.index("cost_modeller"), order.index("benefit_modeller")) and "output_builder" not in order
    first = client.get(url(cid, "/analysis")).json()
    assert first["analysis_scope"] == "combined" and first["id"] == p["analysis_id"]
    assert [s["name"] for s in first["scenarios"]] == ["Worst", "Expected", "Best"]  # proposals are not calculated yet
    assert client.get(url(cid, "/risks")).json()["items"][0]["status"] == "proposed"

    # 4. The human accepts risks and scenarios; resume recalculates with the engine and runs the Output Builder
    accept_all(client, cid, "risks")
    accept_all(client, cid, "scenarios")
    p = resume(client, pid)
    assert p["status"] == "succeeded" and p["awaiting"] is None and p["error"] is None and p["finished_at"]
    assert agents_called(fake_llm)[-1] == "output_builder"
    final = client.get(url(cid, "/analysis")).json()
    assert final["id"] != first["id"] and {s["name"] for s in final["scenarios"]} == {"Worst", "Expected", "Best", "AI worst case", "AI best case"}
    assert {(r["driver_type"], r["parameter"]) for r in final["sensitivity"]} == {("benefit_item", "volume"), ("global", "delay_months")}  # chosen by the agent
    assert not final["stale"] and p["analysis_id"] == final["id"]
    assert [a["status"] for a in p["agents"]] == ["succeeded"] * 5 and [a["agent"] for a in p["agents"]][0] == "scoper"
    out_run = client.get(f"/api/agent-runs/{p['agents'][-1]['agent_run_id']}").json()
    assert out_run["agent"] == "output_builder" and out_run["output"]["analysis_id"] == final["id"] and out_run["pipeline_run_id"] == pid
    assert client.get(url(cid)).json()["status"] == "analysed"
    # exactly two analyses were stored: before and after the Risk agent
    assert db_all(db_engine, "select count(*) from poc6.financial_analyses where case_id = :c", c=cid)[0][0] == 2
    assert db_all(db_engine, "select count(*) from poc6.financial_analyses where case_id = :c and is_current", c=cid)[0][0] == 1


def test_traceability_between_proposals_runs_assumptions_and_sources(client, fake_llm, db_engine):
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid)
    resume(client, pid)
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    resume(client, pid)
    runs = {a["agent_run_id"]: client.get(f"/api/agent-runs/{a['agent_run_id']}").json() for a in pipe(client, pid)["agents"]}
    for coll in ("cost-items", "benefit-items", "assumptions", "risks", "scenarios"):
        for row in client.get(url(cid, f"/{coll}")).json()["items"]:
            if row["source_type"] != "agent":
                continue
            run = runs[row["agent_run_id"]]  # every agent row points at a run of this pipeline
            catalog = {(e["type"], e["id"]) for e in run["input_snapshot"]["source_catalog"]}
            assert all((ref["type"], ref["id"]) in catalog for ref in row["source_refs"]), (coll, row["source_refs"])  # and only cites what the run was given
    llm_cost = next(c for c in client.get(url(cid, "/cost-items")).json()["items"] if c["name"] == "LLM usage")
    assert llm_cost["source_refs"][0]["id"] == vol["id"]
    assert all(r["status"] == "succeeded" and r["pipeline_run_id"] == pid and r["input_hash"] for r in runs.values())


def test_agents_never_change_rows_a_person_accepted(client, fake_llm, db_engine):
    case, vol = case_with_volume(client)
    cid = case["id"]
    client.post(url(cid, "/cost-items"), json={"name": "Platform licence", "cost_type": "recurring", "category": "licence", "amount": "3000.00", "frequency": "monthly",
                                               "start_month": 1, "expected_revision": rev(client, cid)})
    snapshot = lambda: db_all(db_engine, "select id, name, amount, status, source_type, updated_at from poc6.cost_items where source_type = 'user' order by id")  # noqa: E731
    before = snapshot()
    script_all(fake_llm, vol["id"])
    pid = start(client, cid)
    resume(client, pid)
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    resume(client, pid)
    accept_all(client, cid, "risks")
    resume(client, pid)
    assert snapshot() == before
    assert "Platform licence" in str(fake_llm.calls[1][2])  # agents saw the accepted row (read-only)


def test_auto_accept_runs_without_pausing(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid, options={"auto_accept": True, "pause_after_scoper": False})
    p = pipe(client, pid)
    assert p["status"] == "succeeded", p
    assert {c["status"] for c in client.get(url(cid, "/cost-items")).json()["items"]} == {"accepted"}
    assert all(r["status"] == "accepted" for r in client.get(url(cid, "/risks")).json()["items"])


def test_scoper_clarifying_questions_pause_even_without_pause_option(client, fake_llm):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", scoper_out(clarifying_questions=["Which ERP is used?"]))
    pid = start(client, case["id"], agents=["scoper", "cost_modeller"], options={"pause_after_scoper": False})
    p = pipe(client, pid)
    assert p["status"] == "awaiting_review" and p["awaiting"] == "scope_review" and "clarifying" in p["message"]


# ------------------------------------------------------------------ scope restrictions
def accept_only(client, cid, coll, names):
    items = client.get(url(cid, f"/{coll}")).json()["items"]
    decisions = [{"id": i["id"], "status": "accepted" if i["name"] in names else "rejected"} for i in items]
    r = client.post(url(cid, f"/{coll}/review"), json={"decisions": decisions, "expected_revision": rev(client, cid)})
    assert r.status_code == 200, r.text


def modeller_pipeline(client, fake_llm, vol):
    fake_llm.script("cost_modeller", cost_out(vol["id"])).script("benefit_modeller", benefit_out())
    return start(client, client_case(vol), agents=["cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder"])


def client_case(vol):
    return vol["case_id"]


def test_cost_only_gives_preliminary_analysis_and_blocks_risk_and_output(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    pid = modeller_pipeline(client, fake_llm, vol)
    assert pipe(client, pid)["awaiting"] == "item_review"
    accept_only(client, cid, "cost-items", {"Implementation", "Run and support", "LLM usage"})
    accept_only(client, cid, "benefit-items", set())
    p = resume(client, pid)
    assert p["status"] == "awaiting_review" and p["awaiting"] == "item_review" and set(p["blocked_agents"]) == {"risk_sensitivity", "output_builder"}
    assert "Add the missing side" in p["message"]
    a = client.get(url(cid, "/analysis")).json()
    assert a["analysis_scope"] == "cost_only" and any(w["code"] == "benefit.none" for w in a["warnings"]) and p["analysis_id"] == a["id"]
    assert "risk_sensitivity" not in agents_called(fake_llm) and "output_builder" not in agents_called(fake_llm)
    # still blocked on a second resume without the missing side; adding it lets the pipeline continue
    p = resume(client, pid)
    assert p["awaiting"] == "item_review"
    client.post(url(cid, "/benefit-items"), json={"name": "Manual", "benefit_type": "time_saving", "calc_method": "unit_saving", "volume_per_month": "100", "quantity_saved_per_unit": "1",
                                                  "value_per_unit": "50", "expected_revision": rev(client, cid)})
    fake_llm.script("risk_sensitivity", risk_reply).script("output_builder", builder_out)
    p = resume(client, pid)
    assert p["awaiting"] == "risk_review" and client.get(url(cid, "/analysis")).json()["analysis_scope"] == "combined"


def test_benefit_only_gives_preliminary_analysis_and_blocks_risk_and_output(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    pid = modeller_pipeline(client, fake_llm, vol)
    accept_only(client, cid, "cost-items", set())
    accept_only(client, cid, "benefit-items", {"Invoice triage time"})
    p = resume(client, pid)
    a = client.get(url(cid, "/analysis")).json()
    assert a["analysis_scope"] == "benefit_only" and any(w["code"] == "cost.none" for w in a["warnings"])
    assert p["awaiting"] == "item_review" and "risk_sensitivity" not in agents_called(fake_llm)


def test_nothing_accepted_rejects_the_analysis(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    pid = modeller_pipeline(client, fake_llm, vol)
    accept_only(client, cid, "cost-items", set())
    accept_only(client, cid, "benefit-items", set())
    p = resume(client, pid)
    assert p["status"] == "failed" and p["error"].startswith("model.empty") and client.get(url(cid, "/analysis")).status_code == 404
    assert "risk_sensitivity" not in agents_called(fake_llm)


def test_starting_at_risk_or_output_needs_a_combined_valid_model(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    r = client.post(url(cid, "/pipeline-runs"), json={"agents": ["output_builder"], "expected_revision": rev(client, cid)})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "model.empty"
    client.post(url(cid, "/cost-items"), json={"name": "Build", "cost_type": "one_time", "category": "development", "amount": "1000", "expected_revision": rev(client, cid)})
    r = client.post(url(cid, "/pipeline-runs"), json={"agents": ["risk_sensitivity"], "expected_revision": rev(client, cid)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "scope_incomplete"
    assert client.get(url(cid, "/pipeline-runs")).json()["items"] == [] and fake_llm.calls == []


def test_model_validation_error_blocks_the_start_with_422(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    client.post(url(cid, "/cost-items"), json={"name": "Usage", "cost_type": "recurring", "cost_method": "volume_x_unit", "category": "llm_usage", "unit_cost": "1",
                                               "volume_input_key": "missing_key", "frequency": "monthly", "start_month": 1, "expected_revision": rev(client, cid)})
    client.post(url(cid, "/benefit-items"), json={"name": "B", "benefit_type": "other", "calc_method": "fixed_monthly", "fixed_monthly_amount": "10", "expected_revision": rev(client, cid)})
    r = client.post(url(cid, "/pipeline-runs"), json={"agents": ["output_builder"], "expected_revision": rev(client, cid)})
    assert r.status_code == 422 and any(i["code"] == "input.missing_key" for i in r.json()["detail"]["issues"])


def test_partial_pipeline_from_output_builder_on_combined_case(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid, options={"auto_accept": True, "pause_after_scoper": False})
    assert pipe(client, pid)["status"] == "succeeded"
    fake_llm.script("output_builder", builder_out)
    pid2 = start(client, cid, agents=["output_builder"])
    p = pipe(client, pid2)
    assert p["status"] == "succeeded" and p["plan"] == ["analysis", "output_builder"] and agents_called(fake_llm).count("output_builder") == 2


# ------------------------------------------------------------------ failures, retries, timeouts
def test_modeller_failure_fails_the_step_writes_nothing_and_keeps_the_other_run(client, fake_llm, db_engine):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("scoper", scoper_out()).script("cost_modeller", "junk", "junk").script("benefit_modeller", benefit_out())
    pid = start(client, cid, options={"pause_after_scoper": False})
    p = pipe(client, pid)
    assert p["status"] == "failed" and p["error"].startswith("agent_failed") and "cost_modeller" in p["error"] and "invalid_output" in p["error"]
    assert statuses(p) == {"scoper": "succeeded", "cost_modeller": "failed", "benefit_modeller": "succeeded"}
    assert db_all(db_engine, "select count(*) from poc6.cost_items")[0][0] == 0 and db_all(db_engine, "select count(*) from poc6.benefit_items")[0][0] == 0
    ok = next(a for a in p["agents"] if a["agent"] == "benefit_modeller")
    assert client.post(f"/api/agent-runs/{ok['agent_run_id']}/apply", json={}).status_code == 200  # earlier output stays usable
    # a failed pipeline no longer blocks the case: a new one can start
    fake_llm.script("scoper", scoper_out())
    assert client.post(url(cid, "/pipeline-runs"), json={"agents": ["scoper"], "expected_revision": rev(client, cid)}).status_code == 202


def test_retry_inside_pipeline_succeeds_with_two_attempts(client, fake_llm):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", {"scope_summary": "incomplete"}, scoper_out())
    pid = start(client, case["id"], agents=["scoper"])
    p = pipe(client, pid)
    assert p["status"] == "awaiting_review"
    assert client.get(f"/api/agent-runs/{p['agents'][0]['agent_run_id']}").json()["attempt_count"] == 2


@pytest.mark.parametrize("failure,code", [("timeout", "provider_timeout"), ("unavailable", "provider_unavailable")])
def test_provider_failure_stops_the_pipeline_at_that_step(client, fake_llm, failure, code):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", LLMUnavailableError([ProviderError("p", failure, "x")]))
    pid = start(client, case["id"])
    p = pipe(client, pid)
    assert p["status"] == "failed" and code in p["error"] and statuses(p) == {"scoper": "failed"}


def test_agent_time_limit_is_enforced_between_attempts(client, fake_llm):
    client.app_.state.settings.agent_run_timeout_seconds = 0.05
    case, vol = case_with_volume(client)

    def slow_invalid(user):
        time.sleep(0.15)
        return "not json"
    fake_llm.script("scoper", slow_invalid, scoper_out())
    p = pipe(client, start(client, case["id"], agents=["scoper"]))
    assert p["status"] == "failed" and "agent_timeout" in p["error"] and fake_llm.count("scoper") == 1


def test_failure_after_the_engine_keeps_earlier_outputs(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("scoper", scoper_out()).script("cost_modeller", cost_out(vol["id"])).script("benefit_modeller", benefit_out())
    fake_llm.script("risk_sensitivity", "bad", "worse")
    pid = start(client, cid)
    resume(client, pid)
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    p = resume(client, pid)
    assert p["status"] == "failed" and "risk_sensitivity" in p["error"] and statuses(p)["risk_sensitivity"] == "failed"
    assert client.get(url(cid, "/analysis")).status_code == 200 and client.get(url(cid, "/risks")).json()["items"] == []
    assert len(client.get(url(cid, "/cost-items")).json()["items"]) == 3  # accepted items intact


def test_output_builder_failure_is_reported(client, fake_llm):
    case, vol = case_with_volume(client)
    script_all(fake_llm, vol["id"])
    fake_llm.queues["output_builder"] = ["{}", "{}"]
    pid = start(client, case["id"], options={"auto_accept": True, "pause_after_scoper": False})
    p = pipe(client, pid)
    assert p["status"] == "failed" and "output_builder" in p["error"] and statuses(p)["output_builder"] == "failed"


def test_case_edited_while_agents_ran_fails_with_stale_input(client, fake_llm, db_engine):
    case, vol = case_with_volume(client)

    def edit_then_answer(user):
        with db_engine.begin() as c:
            c.execute(text("update poc6.business_cases set revision = revision + 1 where id = :i"), {"i": case["id"]})
        return scoper_out()
    fake_llm.script("scoper", edit_then_answer)
    p = pipe(client, start(client, case["id"], agents=["scoper"]))
    assert p["status"] == "failed" and "stale_input" in p["error"]
    assert client.get(url(case["id"], "/assumptions")).json()["items"] == []


# ------------------------------------------------------------------ persistence, resumption, cancel, concurrency
def test_workflow_resumes_in_a_fresh_process_from_database_state(client, fake_llm, db_engine):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from tests.conftest import TEST_API_KEY

    case, vol = case_with_volume(client)
    script_all(fake_llm, vol["id"])
    pid = start(client, case["id"])
    assert pipe(client, pid)["awaiting"] == "scope_review"
    with TestClient(create_app(engine=db_engine, llm=fake_llm), headers={"X-API-Key": TEST_API_KEY}) as second:  # "restart": new app, same database
        p = resume(second, pid)
        assert p["awaiting"] == "item_review" and statuses(p)["cost_modeller"] == "succeeded"


def test_second_pipeline_blocked_while_one_is_active_and_resume_cancel_rules(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("scoper", scoper_out())
    pid = start(client, cid, agents=["scoper"])
    r = client.post(url(cid, "/pipeline-runs"), json={"expected_revision": rev(client, cid)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "pipeline_running"
    fake_llm.script("scoper", scoper_out())
    r = client.post(url(cid, "/agent-runs"), json={"agent": "scoper", "expected_revision": rev(client, cid)})  # a pause does not block single runs
    assert r.status_code == 202
    cancelled = client.post(f"/api/pipeline-runs/{pid}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert client.post(f"/api/pipeline-runs/{pid}/resume", json={}).status_code == 409
    assert client.post(f"/api/pipeline-runs/{pid}/cancel").status_code == 409
    assert client.post("/api/pipeline-runs/00000000-0000-0000-0000-000000000000/resume", json={}).status_code == 404


def test_resume_checks_expected_revision_when_given(client, fake_llm):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", scoper_out())
    pid = start(client, case["id"], agents=["scoper"])
    r = client.post(f"/api/pipeline-runs/{pid}/resume", json={"expected_revision": 999})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    assert pipe(client, pid)["status"] == "awaiting_review"


def test_pipeline_start_requires_current_revision(client, fake_llm):
    case, vol = case_with_volume(client)
    assert client.post(url(case["id"], "/pipeline-runs"), json={}).status_code == 422
    r = client.post(url(case["id"], "/pipeline-runs"), json={"expected_revision": 1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    r = client.post(url(case["id"], "/pipeline-runs"), json={"expected_revision": rev(client, case["id"])}, headers={"If-Match": "999"})
    assert r.status_code == 422  # body and header disagree (Stage 2 rule)


def test_cancel_stops_before_the_next_step(client, fake_llm, db_engine):
    case, vol = case_with_volume(client)
    cid = case["id"]
    def cancel_during_scoper(user):
        with db_engine.begin() as c:
            c.execute(text("update poc6.pipeline_runs set status = 'cancelled' where case_id = :c"), {"c": cid})
        return scoper_out()
    fake_llm.script("scoper", cancel_during_scoper)
    pid = start(client, cid, options={"pause_after_scoper": False})
    p = pipe(client, pid)
    assert p["status"] == "cancelled" and agents_called(fake_llm) == ["scoper"]


def test_pipeline_listing_and_unknown_run(client, fake_llm):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", scoper_out())
    pid = start(client, case["id"], agents=["scoper"])
    items = client.get(url(case["id"], "/pipeline-runs")).json()["items"]
    assert [i["id"] for i in items] == [pid]
    assert client.get("/api/pipeline-runs/00000000-0000-0000-0000-000000000000").status_code == 404


def test_edits_during_a_pause_are_respected_by_the_engine(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid, options={"pause_after_scoper": False})
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    impl = next(c for c in client.get(url(cid, "/cost-items")).json()["items"] if c["name"] == "Implementation")
    client.patch(url(cid, f"/cost-items/{impl['id']}"), json={"amount": "100000", "expected_revision": rev(client, cid)})
    resume(client, pid)
    exp = next(s for s in client.get(url(cid, "/analysis")).json()["scenarios"] if s["kind"] == "expected")
    assert exp["initial_investment"] == "100000.00"
