"""Human review restrictions, approval authority, pipeline retry (mocked LLM)."""
from __future__ import annotations

import pytest

from tests.agents.helpers import accept_all, benefit_out, builder_out, case_with_volume, cost_out, make_case, rev, risk_out, scoper_out, url
from tests.agents.test_pipeline import pipe, risk_reply, script_all, start, statuses

pytestmark = pytest.mark.db


# ------------------------------------------------------------------ nothing is accepted automatically
def test_auto_accept_is_refused_unless_the_operator_enabled_the_demo_switch(client, fake_llm):
    case, _ = case_with_volume(client)
    r = client.post(url(case["id"], "/pipeline-runs"), json={"expected_revision": rev(client, case["id"]), "options": {"auto_accept": True}})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "auto_accept_disabled"
    fake_llm.script("cost_modeller", cost_out(None))
    run = client.post(url(case["id"], "/agent-runs"), json={"agent": "cost_modeller", "expected_revision": rev(client, case["id"])}).json()
    r = client.post(f"/api/agent-runs/{run['id']}/apply", json={"auto_accept": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "auto_accept_disabled"
    assert client.get(url(case["id"], "/cost-items")).json()["items"] == []  # refused before anything was written


def test_pipeline_leaves_every_proposal_proposed_until_a_person_decides(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    script_all(fake_llm, vol["id"])
    pid = start(client, cid)
    assert pipe(client, pid)["awaiting"] == "scope_review"
    client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    p = pipe(client, pid)
    assert p["awaiting"] == "item_review"
    for coll in ("cost-items", "benefit-items"):
        assert {i["status"] for i in client.get(url(cid, f"/{coll}")).json()["items"]} == {"proposed"}
    assert client.get(url(cid, "/analysis")).status_code == 404  # nothing proposed reaches the engine


# ------------------------------------------------------------------ retry
def test_failed_pipeline_can_be_retried_from_the_failed_step(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.queues["scoper"] = ["{}", "{}"]
    pid = start(client, cid)
    p = pipe(client, pid)
    assert p["status"] == "failed" and statuses(p)["scoper"] == "failed"
    fake_llm.script("scoper", scoper_out())
    r = client.post(f"/api/pipeline-runs/{pid}/retry", json={"expected_revision": rev(client, cid)})
    assert r.status_code == 202, r.text
    new = pipe(client, r.json()["id"])
    assert new["id"] != pid and new["status"] == "awaiting_review" and new["awaiting"] == "scope_review"
    assert pipe(client, pid)["status"] == "failed"  # the failed run stays as history
    assert len(client.get(url(cid, "/pipeline-runs")).json()["items"]) == 2


def test_retry_after_a_late_failure_starts_at_that_step_and_keeps_accepted_items(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("scoper", scoper_out()).script("cost_modeller", cost_out(vol["id"])).script("benefit_modeller", benefit_out())
    fake_llm.queues["risk_sensitivity"] = ["{}", "{}"]
    pid = start(client, cid)
    client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    assert pipe(client, pid)["status"] == "failed"
    fake_llm.script("risk_sensitivity", risk_reply)
    r = client.post(f"/api/pipeline-runs/{pid}/retry", json={"expected_revision": rev(client, cid)})
    assert r.status_code == 202, r.text
    new = pipe(client, r.json()["id"])
    assert new["status"] == "awaiting_review" and new["awaiting"] == "risk_review"
    assert fake_llm.count("cost_modeller") == 1 and fake_llm.count("scoper") == 1  # earlier steps were not repeated
    assert {i["status"] for i in client.get(url(cid, "/risks")).json()["items"]} == {"proposed"}


def test_only_failed_or_cancelled_pipelines_can_be_retried(client, fake_llm):
    case, vol = case_with_volume(client)
    fake_llm.script("scoper", scoper_out())
    pid = start(client, case["id"])
    r = client.post(f"/api/pipeline-runs/{pid}/retry", json={"expected_revision": rev(client, case["id"])})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_retryable"
    assert client.post("/api/pipeline-runs/00000000-0000-0000-0000-000000000000/retry", json={"expected_revision": 1}).status_code == 404


# ------------------------------------------------------------------ approval authority
def test_authority_states_that_approval_is_interim_and_unverified(client):
    a = client.get("/api/approvals/authority").json()
    assert a["authentication"] == "shared_api_key" and a["individual_identity_verified"] is False and a["approval_enabled"] is True
    assert "not verified" in a["reason"]


def test_approval_needs_a_report_and_a_name(client):
    case = make_case(client)
    r = client.post(url(case["id"], "/approvals"), json={}, headers={})
    assert r.status_code == 422  # report_id and approver_name are required
    r = client.post(url(case["id"], "/approvals"), json={"report_id": "00000000-0000-0000-0000-000000000000", "approver_name": "A. Person"})
    assert r.status_code == 404
    assert client.get(url(case["id"])).json()["status"] == "draft"
    assert client.post("/api/business-cases/00000000-0000-0000-0000-000000000000/approvals",
                       json={"report_id": "00000000-0000-0000-0000-000000000000", "approver_name": "A"}).status_code == 404


def test_case_status_cannot_be_set_to_approved_through_the_api(client):
    case = make_case(client)
    for status in ("approved", "in_review"):
        r = client.patch(url(case["id"]), json={"status": status, "expected_revision": case["revision"]})
        assert r.status_code == 422, status
    assert client.get(url(case["id"])).json()["status"] == "draft"


def test_review_status_lists_pending_work_and_no_signoff_yet(client, fake_llm):
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("cost_modeller", cost_out(vol["id"]))
    run = client.post(url(cid, "/agent-runs"), json={"agent": "cost_modeller", "expected_revision": rev(client, cid)}).json()
    client.post(f"/api/agent-runs/{run['id']}/apply", json={})
    s = client.get(url(cid, "/review-status")).json()
    assert s["pending"]["cost_items"] == 3 and s["can_generate_report"] is False and s["can_deliver_to_client"] is False
    by = {x["key"]: x for x in s["stages"]}
    assert by["item_review"]["state"] == "pending" and "4 proposal" in by["item_review"]["detail"]  # 3 costs + 1 assumption
    assert by["final_signoff"]["state"] == "pending"
    assert s["authority"]["approval_enabled"] is True and s["approval"] is None
