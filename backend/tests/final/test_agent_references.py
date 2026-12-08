"""Pricing/benchmark traceability for the Cost and Benefit Modeller (mocked LLM; no live provider)."""
from __future__ import annotations

import pytest

from tests.agents.conftest import snapshot_of
from tests.agents.helpers import benefit_item, benefit_out, case_with_volume, cost_item, cost_out, post_run, url
from tests.agents.test_agent_rules import base_snapshot, check
from app.models.agent_io import BenefitModellerOutput, CostModellerOutput

REF = "11111111-1111-1111-1111-111111111111"


def snap_with_reference(status="verified"):
    return base_snapshot(source_catalog=[{"type": "reference", "id": REF, "label": "Senior engineer day rate"}],
                         reference_data=[{"id": REF, "name": "Senior engineer day rate", "verification_status": status}])


def cited(**over):
    return cost_item("Build", source_refs=[{"type": "reference", "id": REF}], **over)


# ------------------------------------------------------------------ rules
def test_estimation_range_is_required_for_cost_and_benefit_proposals():
    missing = cost_item("Build", uncertainty_low_rate=None, uncertainty_high_rate=None)
    issues = check("cost_modeller", CostModellerOutput, cost_out(None, cost_items=[missing]), base_snapshot())
    assert any("estimation range is required" in i for i in issues)
    ben = benefit_item(uncertainty_low_rate=None, uncertainty_high_rate=None)
    issues = check("benefit_modeller", BenefitModellerOutput, benefit_out(benefit_items=[ben]), base_snapshot())
    assert any("estimation range is required" in i for i in issues)


def test_a_cited_reference_must_exist_in_the_catalog():
    issues = check("cost_modeller", CostModellerOutput, cost_out(None, cost_items=[cited()]), base_snapshot())
    assert any("reference" in i and "not in source_catalog" in i for i in issues)
    assert not [i for i in check("cost_modeller", CostModellerOutput, cost_out(None, cost_items=[cited()]), snap_with_reference()) if "source_catalog" in i]


def test_unverified_reference_cannot_support_high_confidence():
    item = cited(confidence="high", evidence_type="document_supported")
    out = cost_out(None, cost_items=[item])
    assert any("unverified" in i for i in check("cost_modeller", CostModellerOutput, out, snap_with_reference("unverified")))
    assert not any("unverified" in i for i in check("cost_modeller", CostModellerOutput, out, snap_with_reference("verified")))


def test_ai_inferred_values_never_get_high_confidence_for_costs_either():
    out = cost_out(None, cost_items=[cost_item("Build", confidence="high")])
    assert any("ai_inferred value cannot have high confidence" in i for i in check("cost_modeller", CostModellerOutput, out, base_snapshot()))


def test_ai_inferred_revenue_upside_cannot_count_towards_roi():
    rev = benefit_item("Upsell", benefit_type="revenue_uplift", calc_method="fixed_monthly", volume_input_key=None, quantity_saved_per_unit=None,
                       value_per_unit=None, fixed_monthly_amount="1000", include_in_roi=True)
    issues = check("benefit_modeller", BenefitModellerOutput, benefit_out(benefit_items=[rev]), base_snapshot())
    assert any("revenue upside must be a capacity benefit" in i for i in issues)
    ok = benefit_item("Upsell", benefit_type="revenue_uplift", calc_method="fixed_monthly", volume_input_key=None, quantity_saved_per_unit=None,
                      value_per_unit=None, fixed_monthly_amount="1000", include_in_roi=False)
    assert not [i for i in check("benefit_modeller", BenefitModellerOutput, benefit_out(benefit_items=[ok]), base_snapshot()) if "revenue" in i]


# ------------------------------------------------------------------ through the API
def ref_body(**over):
    return {"library": "dev_rate_card", "name": "Senior engineer day rate", "unit": "per day", "currency": "EUR", "value_low": "500", "value_expected": "600",
            "value_high": "750", "source_name": "Internal rate card (test fixture)", "assumptions": "Blended rate", "confidence": "medium"} | over


@pytest.mark.db
def test_snapshot_carries_only_the_relevant_active_libraries_and_catalog_entries(client, fake_llm):
    case, _ = case_with_volume(client)
    rc = client.post("/api/reference-data", json=ref_body()).json()
    client.post("/api/reference-data", json=ref_body(library="time_saving", name="Keying", unit="minutes per unit", currency=None))
    retired = client.post("/api/reference-data", json=ref_body(name="Old rate")).json()
    client.patch(f"/api/reference-data/{retired['id']}", json={"active": False})
    seen = {}
    fake_llm.script("cost_modeller", lambda user: seen.update(snapshot_of(user)) or cost_out(None, cost_items=[cited_with(rc["id"])]))
    run = client.get(f"/api/agent-runs/{post_run(client, case['id'], 'cost_modeller').json()['id']}").json()
    assert run["status"] == "succeeded", run["error"]
    assert [r["id"] for r in seen["reference_data"]] == [rc["id"]]  # not the benefit library, not the retired row
    assert {"type": "reference", "id": rc["id"], "label": "Senior engineer day rate"} in seen["source_catalog"]
    assert "reference_data_notice" not in seen
    assert client.post(f"/api/agent-runs/{run['id']}/apply", json={}).status_code == 200
    item = client.get(url(case["id"], "/cost-items")).json()["items"][0]
    assert item["status"] == "proposed" and item["source_refs"] == [{"type": "reference", "id": rc["id"]}]  # never auto-accepted


def cited_with(ref_id):
    return cost_item("Build", source_refs=[{"type": "reference", "id": ref_id}])


@pytest.mark.db
def test_no_library_rows_means_an_explicit_no_invention_notice(client, fake_llm):
    case, _ = case_with_volume(client)
    seen = {}
    fake_llm.script("cost_modeller", lambda user: seen.update(snapshot_of(user)) or cost_out(None))
    post_run(client, case["id"], "cost_modeller")
    assert seen["reference_data"] == [] and "ai_inferred" in seen["reference_data_notice"]


@pytest.mark.db
def test_an_invented_reference_id_fails_the_run_and_changes_nothing(client, fake_llm):
    case, _ = case_with_volume(client)
    bad = cited_with("22222222-2222-2222-2222-222222222222")
    fake_llm.script("cost_modeller", cost_out(None, cost_items=[bad]), cost_out(None, cost_items=[bad]))
    run = client.get(f"/api/agent-runs/{post_run(client, case['id'], 'cost_modeller').json()['id']}").json()
    assert run["status"] == "failed" and run["error"].startswith("invalid_output") and run["attempt_count"] == 2
    assert client.get(url(case["id"], "/cost-items")).json()["items"] == []


@pytest.mark.db
def test_prompts_forbid_prices_from_memory_and_are_versioned(client, fake_llm):
    case, _ = case_with_volume(client)
    fake_llm.script("benefit_modeller", benefit_out())
    run = client.get(f"/api/agent-runs/{post_run(client, case['id'], 'benefit_modeller').json()['id']}").json()
    assert run["prompt_version"] == "benefit-modeller-2"
    system = fake_llm.calls[0][1]
    assert "NEVER state a benchmark" in system and "reference" in system
