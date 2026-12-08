"""POC 4 import through the API: preview, snapshot, review, apply, provenance, trace, failures. Real PostgreSQL, mocked POC 4."""
import pytest
from sqlalchemy import text

from tests.agents.helpers import make_case, modelled_case, rev, url
from tests.stage4.poc4_fixtures import AID, DID, FakePoc4


def start_import(client, case_id, **over):
    body = {"source_system": "poc4", "source_ref": {"analysis_id": AID}, "expected_revision": rev(client, case_id)} | over
    return client.post(url(case_id, "/imports"), json=body)


def new_import(client):
    case = make_case(client, mode="integrated")
    r = start_import(client, case["id"])
    assert r.status_code == 201, r.text
    return case, r.json()


def by_path(imp, path):
    return next(i for i in imp["items"] if i["source_path"] == path)


def decide(client, case_id, imp_id, item_id, **body):
    return client.patch(url(case_id, f"/imports/{imp_id}/items/{item_id}"), json=body)


def accept_all(client, case_id, imp):
    for it in imp["items"]:
        assert decide(client, case_id, imp["id"], it["id"], decision="accepted").status_code == 200


def count(db_engine, sql, **p):
    with db_engine.begin() as c:
        return c.execute(text(sql), p).scalar_one()


# ------------------------------------------------------------------ integrations / preview
def test_integrations_status_configured_and_reachable(client):
    r = client.get("/api/integrations").json()
    assert r["items"] == [{"key": "poc4", "configured": True, "reachable": True}]


def test_integrations_status_when_poc4_is_down_is_a_state_not_an_error(client, poc4):
    poc4.set("/api/documents", (503, {"detail": "down"}))
    assert client.get("/api/integrations").json()["items"][0] == {"key": "poc4", "configured": True, "reachable": False}


def test_integrations_status_when_not_configured(bare_client):
    assert bare_client.get("/api/integrations").json()["items"][0] == {"key": "poc4", "configured": False, "reachable": False}
    r = bare_client.get("/api/integrations/poc4/documents")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "source_unavailable"


def test_document_list_proxy_and_unavailable(client, poc4):
    assert client.get("/api/integrations/poc4/documents").json()["items"][0]["analysis_id"] == AID
    poc4.set("/api/documents", [__import__("httpx").ConnectError("down")])
    r = client.get("/api/integrations/poc4/documents")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "source_unavailable"


def test_preview_returns_items_and_warnings_and_saves_nothing(client, db_engine, poc4):
    r = client.get(f"/api/integrations/poc4/analyses/{AID}/preview")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["process"]["title"] == "Supplier invoice handling" and body["source_version"] == "fp123"
    assert {i["entity_type"] for i in body["items"]} == {"process_step", "bottleneck", "opportunity", "simulation_input", "simulation_scenario"}
    assert {w["code"] for w in body["warnings"]} == {"ai_estimates"}
    assert count(db_engine, "select count(*) from poc6.poc_imports") == 0 and poc4.methods == {"GET"}


def test_preview_errors_map_to_the_documented_statuses(client, poc4):
    assert client.get("/api/integrations/poc4/analyses/nope/preview").status_code == 404
    poc4.set(f"/api/analyses/{AID}", {"id": AID})
    r = client.get(f"/api/integrations/poc4/analyses/{AID}/preview")
    assert r.status_code == 502 and r.json()["detail"]["code"] == "source_contract_mismatch"
    poc4.set(f"/api/analyses/{AID}", (500, {"detail": "x"}))
    r = client.get(f"/api/integrations/poc4/analyses/{AID}/preview")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "source_unavailable"


def test_endpoints_need_the_api_key(client):
    assert client.get("/api/integrations", headers={"X-API-Key": "wrong-wrong-wrong-0000"}).status_code == 401


# ------------------------------------------------------------------ saving a snapshot
def test_saving_stores_a_snapshot_with_provenance_and_changes_no_model_rows(client, db_engine):
    case = make_case(client, mode="integrated")
    before = rev(client, case["id"])
    r = start_import(client, case["id"])
    assert r.status_code == 201 and r.headers["Location"].endswith(f"/imports/{r.json()['id']}")
    imp = r.json()
    assert imp["status"] == "imported" and imp["source_system"] == "poc4" and imp["source_ref"]["analysis_id"] == AID and imp["source_ref"]["document_id"] == DID
    assert imp["source_version"] == "fp123" and len(imp["snapshot_hash"]) == 64 and imp["validation_report"]["summary"]["error"] == 0
    assert all(i["decision"] == "pending" and i["current_value"] == i["mapped_value"] and i["user_edited"] is False for i in imp["items"])
    assert by_path(imp, "simulation.scenarios[1]")["is_ai_estimate"] is True
    assert rev(client, case["id"]) == before  # nothing applied, so the case and its analysis are untouched
    for table in ("case_inputs", "benefit_items", "assumptions", "risks"):
        assert count(db_engine, f"select count(*) from poc6.{table} where case_id = :c and source_type = 'import'", c=case["id"]) == 0
    assert count(db_engine, "select count(*) from poc6.poc_imports where snapshot ? 'stage4'") == 1


def test_snapshot_is_frozen_later_poc4_changes_do_not_alter_it(client, poc4):
    case, imp = new_import(client)
    s4 = poc4.edit(f"/api/analyses/{AID}/stage4")
    s4["simulation"]["scenarios"][1]["time_reduction_pct"] = 99
    poc4.set(f"/api/analyses/{AID}/stage4", s4)
    again = client.get(url(case["id"], f"/imports/{imp['id']}")).json()
    assert by_path(again, "simulation.scenarios[1]")["original_value"]["time_reduction_pct"] == 35 and again["snapshot_hash"] == imp["snapshot_hash"]


def test_save_failures_leave_nothing_behind(client, db_engine, poc4):
    case = make_case(client, mode="integrated")
    poc4.set(f"/api/analyses/{AID}", (503, {"detail": "down"}))
    r = start_import(client, case["id"])
    assert r.status_code == 503 and r.json()["detail"]["code"] == "source_unavailable"
    poc4.set(f"/api/analyses/{AID}", {"nonsense": True})
    assert start_import(client, case["id"]).status_code == 502
    assert count(db_engine, "select count(*) from poc6.poc_imports") == 0
    assert client.post(url(case["id"], "/imports"), json={"source_system": "poc4", "source_ref": {}}).status_code == 422
    assert client.post(url(case["id"], "/imports"), json={"source_system": "poc4_file", "source_ref": {"analysis_id": "x"}}).status_code == 422


def test_save_respects_revision_and_locked_cases(client, db_engine):
    case = make_case(client, mode="integrated")
    assert start_import(client, case["id"], expected_revision=99).status_code == 409
    with db_engine.begin() as c:
        c.execute(text("update poc6.business_cases set status = 'approved' where id = :i"), {"i": case["id"]})
    r = start_import(client, case["id"], expected_revision=None)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "case_locked"


def test_history_and_detail(client):
    case, imp = new_import(client)
    hist = client.get(url(case["id"], "/imports")).json()["items"]
    assert [h["id"] for h in hist] == [imp["id"]] and hist[0]["item_count"] == len(imp["items"])
    assert client.get(url(case["id"], f"/imports/{imp['id']}")).json()["counts"]["pending"] == len(imp["items"])
    assert client.get(url(case["id"], "/imports/00000000-0000-0000-0000-000000000000")).status_code == 404
    other = make_case(client)
    assert client.get(url(other["id"], f"/imports/{imp['id']}")).status_code == 404  # another case's import is not reachable


# ------------------------------------------------------------------ review
def test_accept_reject_and_edit_items(client):
    case, imp = new_import(client)
    cid, iid = case["id"], imp["id"]
    vol = by_path(imp, "simulation.inputs.monthly_volume")
    r = decide(client, cid, iid, vol["id"], decision="accepted")
    assert r.status_code == 200 and r.json()["decision"] == "accepted" and r.json()["user_edited"] is False
    r = decide(client, cid, iid, vol["id"], current_value={"value_numeric": "1800"})
    j = r.json()
    assert j["current_value"]["value_numeric"] == "1800" and j["mapped_value"]["value_numeric"] == "2000" and j["original_value"] == {"monthly_volume": 2000}
    assert j["user_edited"] is True and j["decision"] == "accepted" and j["validation_status"] == "ok"
    rej = decide(client, cid, iid, by_path(imp, "bottlenecks.findings[0]")["id"], decision="rejected")
    assert rej.json()["decision"] == "rejected"
    counts = client.get(url(cid, f"/imports/{iid}")).json()["counts"]
    assert counts["accepted"] == 1 and counts["rejected"] == 1


def test_edits_are_validated_and_restricted(client):
    case, imp = new_import(client)
    vol = by_path(imp, "simulation.inputs.monthly_volume")
    bad = decide(client, case["id"], imp["id"], vol["id"], current_value={"value_numeric": "-5"}).json()
    assert bad["validation_status"] == "error" and "value_numeric" in bad["validation_messages"][0]
    assert decide(client, case["id"], imp["id"], vol["id"], current_value={"nonsense": 1}).status_code == 422
    assert decide(client, case["id"], imp["id"], vol["id"]).status_code == 422
    ctx = by_path(imp, "simulation.scenarios[1].savings.monthly_cost_saved")
    assert decide(client, case["id"], imp["id"], ctx["id"], current_value={"label": "x"}).status_code == 422  # context-only items are read-only


def test_review_item_of_another_import_is_404(client):
    case, imp = new_import(client)
    other, imp2 = new_import(client)
    assert decide(client, case["id"], imp["id"], imp2["items"][0]["id"], decision="accepted").status_code == 404


# ------------------------------------------------------------------ apply
def test_apply_creates_proposals_with_full_provenance_and_no_amounts(client, db_engine):
    case, imp = new_import(client)
    cid = case["id"]
    accept_all(client, cid, imp)
    before = rev(client, cid)
    r = client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": before})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["created"] == {"case_inputs": 7, "benefit_items": 1, "assumptions": 3, "risks": 1} and out["revision"] == before + 1
    assert [s["reason"] for s in out["skipped"]] == ["context_only"] * 3
    assert r.headers["X-Case-Revision"] == str(before + 1)

    benefit = client.get(url(cid, "/benefit-items")).json()["items"][0]
    assert benefit["source_type"] == "import" and benefit["status"] == "proposed" and benefit["evidence_type"] == "ai_inferred"
    assert all(benefit[f] is None for f in ("value_per_unit", "quantity_saved_per_unit", "fixed_monthly_amount", "volume_per_month", "volume_input_key"))
    ref = benefit["source_refs"][0]
    item = by_path(client.get(url(cid, f"/imports/{imp['id']}")).json(), "opportunities.opportunities[0]")
    assert benefit["import_item_id"] == item["id"] and ref == {"type": "import_item", "id": item["id"], "system": "poc4", "path": "opportunities.opportunities[0]", "label": "POC 4 opportunity"}
    assert item["target_id"] == benefit["id"]

    assumptions = client.get(url(cid, "/assumptions")).json()["items"]
    assert len(assumptions) == 3 and all(a["status"] == "proposed" and a["source_type"] == "import" and a["validated"] is False for a in assumptions)
    assert any("35% reduction in process time" in a["statement"] and "not a confirmed saving" in a["statement"] for a in assumptions)

    inputs = {i["key"]: i for i in client.get(url(cid, "/inputs")).json()["items"]}
    assert inputs["monthly_volume"]["status"] == "accepted" and inputs["monthly_volume"]["unit"] == "cases/month" and inputs["monthly_volume"]["source_type"] == "import"
    assert inputs["process_step_01"]["value_text"].startswith("Step: Receive invoice") and inputs["process_step_01"]["value_numeric"] is None
    with db_engine.begin() as c:
        risk = c.execute(text("select status, source_type, impact, source_refs from poc6.risks where case_id = :c"), {"c": cid}).one()
        assert (risk.status, risk.source_type, risk.impact) == ("proposed", "import", "high") and risk.source_refs[0]["system"] == "poc4"
        assert c.execute(text("select status from poc6.poc_imports where id = :i"), {"i": imp["id"]}).scalar() == "applied"
        events = [r[0] for r in c.execute(text("select event_type from poc6.case_events where case_id = :c"), {"c": cid})]
    assert "import.applied" in events and "import.saved" in events


def test_apply_only_uses_accepted_items(client):
    case, imp = new_import(client)
    cid = case["id"]
    decide(client, cid, imp["id"], by_path(imp, "simulation.inputs.monthly_volume")["id"], decision="accepted")
    decide(client, cid, imp["id"], by_path(imp, "opportunities.opportunities[0]")["id"], decision="rejected")
    out = client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).json()
    assert out["created"] == {"case_inputs": 1, "benefit_items": 0, "assumptions": 0, "risks": 0}
    assert client.get(url(cid, "/benefit-items")).json()["items"] == []  # pending and rejected items never reach the model


def test_user_edits_are_applied_and_flagged(client):
    case, imp = new_import(client)
    cid = case["id"]
    vol = by_path(imp, "simulation.inputs.monthly_volume")
    decide(client, cid, imp["id"], vol["id"], decision="accepted")
    decide(client, cid, imp["id"], vol["id"], current_value={"value_numeric": "1800"})
    client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)})
    row = next(i for i in client.get(url(cid, "/inputs")).json()["items"] if i["key"] == "monthly_volume")
    assert row["value_numeric"] == "1800.0000" and row["user_edited"] is True


def test_apply_refuses_nothing_accepted_errors_and_repeats(client, poc4):
    case, imp = new_import(client)
    cid = case["id"]
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).json()["detail"]["code"] == "nothing_accepted"
    # an accepted item with an error blocks apply (api-design.md section 4)
    vol = by_path(imp, "simulation.inputs.monthly_volume")
    decide(client, cid, imp["id"], vol["id"], decision="accepted")
    decide(client, cid, imp["id"], vol["id"], current_value={"value_numeric": "-1"})
    r = client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "import_has_errors" and r.json()["detail"]["issues"][0]["path"] == "simulation.inputs.monthly_volume"
    assert client.get(url(cid, "/inputs")).json()["items"] == []
    decide(client, cid, imp["id"], vol["id"], current_value={"value_numeric": "1500"})
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).status_code == 200
    again = client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "import_not_open"
    assert decide(client, cid, imp["id"], vol["id"], decision="rejected").status_code == 409  # an applied import is closed to review


def test_out_of_range_poc4_percentage_blocks_apply_until_rejected(client, poc4):
    s4 = poc4.edit(f"/api/analyses/{AID}/stage4")
    s4["simulation"]["scenarios"][2]["effort_reduction_pct"] = -5
    poc4.set(f"/api/analyses/{AID}/stage4", s4)
    case, imp = new_import(client)
    assert imp["validation_report"]["summary"]["error"] == 1
    bad = by_path(imp, "simulation.scenarios[2]")
    assert bad["validation_status"] == "error"
    decide(client, case["id"], imp["id"], bad["id"], decision="accepted")
    r = client.post(url(case["id"], f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, case["id"])})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "import_has_errors"
    decide(client, case["id"], imp["id"], bad["id"], decision="rejected")
    decide(client, case["id"], imp["id"], by_path(imp, "simulation.inputs.monthly_volume")["id"], decision="accepted")
    assert client.post(url(case["id"], f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, case["id"])}).status_code == 200


def test_apply_checks_revision_and_lock(client, db_engine):
    case, imp = new_import(client)
    cid = case["id"]
    decide(client, cid, imp["id"], by_path(imp, "simulation.inputs.monthly_volume")["id"], decision="accepted")
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={}).status_code == 422  # revision is mandatory for a write
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": 42}).json()["detail"]["code"] == "revision_conflict"
    with db_engine.begin() as c:
        c.execute(text("update poc6.business_cases set status = 'in_review' where id = :i"), {"i": cid})
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).json()["detail"]["code"] == "case_locked"


def test_existing_input_is_never_overwritten(client):
    case = make_case(client, mode="integrated")
    cid = case["id"]
    client.post(url(cid, "/inputs"), json={"category": "volume", "key": "monthly_volume", "label": "Volume", "value_numeric": "777", "unit": "cases/month", "expected_revision": rev(client, cid)})
    imp = start_import(client, cid).json()
    vol = by_path(imp, "simulation.inputs.monthly_volume")
    assert vol["validation_status"] == "warning" and "already exists" in vol["validation_messages"][0]
    decide(client, cid, imp["id"], vol["id"], decision="accepted")
    out = client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).json()
    assert out["created"]["case_inputs"] == 0 and out["skipped"][0]["reason"] == "input.duplicate_key"
    assert next(i for i in client.get(url(cid, "/inputs")).json()["items"] if i["key"] == "monthly_volume")["value_numeric"] == "777.0000"


def test_trace_points_back_to_the_poc4_entity_and_path(client):
    case, imp = new_import(client)
    cid = case["id"]
    accept_all(client, cid, imp)
    client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)})
    benefit = client.get(url(cid, "/benefit-items")).json()["items"][0]
    t = client.get(url(cid, f"/imports/{imp['id']}/trace/benefit_item/{benefit['id']}")).json()
    assert t["source_path"] == "opportunities.opportunities[0]" and t["source_entity_id"] == "o1" and t["source_ref"]["analysis_id"] == AID
    assert t["original_value"]["title"] == "Automate invoice capture" and t["is_ai_estimate"] is True and len(t["snapshot_hash"]) == 64
    assert client.get(url(cid, f"/imports/{imp['id']}/trace/benefit_item/00000000-0000-0000-0000-000000000000")).status_code == 404
    assert client.get(url(cid, f"/imports/{imp['id']}/trace/cost_item/{benefit['id']}")).status_code == 422


def test_poc4_is_never_written_to_and_estimates_never_become_confirmed_savings(client, fake_llm, poc4):
    """Imported estimates are proposals: they do not change engine results until a user accepts rows and re-runs the analysis."""
    case, _ = modelled_case(client, fake_llm)
    cid = case["id"]
    first = client.post(url(cid, "/analysis"), json={}).json()
    imp = start_import(client, cid).json()
    accept_all(client, cid, imp)
    assert client.post(url(cid, f"/imports/{imp['id']}/apply"), json={"expected_revision": rev(client, cid)}).status_code == 200
    assert client.get(url(cid, "/analysis")).json()["stale"] is True  # the model changed, so the old analysis is flagged stale
    second = client.post(url(cid, "/analysis"), json={}).json()
    pick = lambda a: [(s["kind"], s["total_costs"], s["total_benefits"], s["net_benefit"], s["roi"]) for s in a["scenarios"]]  # noqa: E731
    assert pick(first) == pick(second)
    assert poc4.methods == {"GET"}
    assert all(m == "GET" for m, _ in poc4.calls)
