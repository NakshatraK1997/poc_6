"""Builders for valid agent answers (matching the worked example of financial-model.md section 11) and API shortcuts."""
from __future__ import annotations

from tests.agents.conftest import snapshot_of


def rev(client, case_id) -> int:
    return client.get(f"/api/business-cases/{case_id}").json()["revision"]


def make_case(client, **over) -> dict:
    body = {"title": "Invoice automation", "mode": "independent", "company_name": "Acme", "industry": "finance",
            "use_case_title": "Invoice triage", "use_case_description": "Automate triage of incoming supplier invoices with an LLM."} | over
    r = client.post("/api/business-cases", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def add_volume(client, case_id) -> dict:
    r = client.post(f"/api/business-cases/{case_id}/inputs", json={
        "category": "volume", "key": "monthly_volume", "label": "Monthly volume", "value_numeric": "2000", "unit": "cases/month",
        "expected_revision": rev(client, case_id)})
    assert r.status_code == 201, r.text
    return r.json()


def case_with_volume(client) -> tuple[dict, dict]:
    case = make_case(client)
    return case, add_volume(client, case["id"])


def url(case_id, tail="") -> str:
    return f"/api/business-cases/{case_id}{tail}"


# ------------------------------------------------------------------ valid agent answers
def scoper_out(**over) -> dict:
    return {"use_case_statement": "Triage supplier invoices automatically.", "scope_summary": "Invoice intake and routing only.",
            "out_of_scope": ["Payment execution"], "success_measures": ["Shorter handling time"], "affected_processes": ["Accounts payable"],
            "required_inputs": [{"key": "monthly_volume", "label": "Monthly volume", "unit": "cases/month", "why_needed": "Drives benefits and usage costs", "status": "provided"},
                                {"key": "loaded_hourly_rate", "label": "Loaded hourly rate", "unit": "currency/hour", "why_needed": "Values saved time", "status": "missing"}],
            "assumptions": [{"statement": "Invoices arrive as PDF.", "category": "scope", "impact_level": "low", "confidence": "medium", "evidence_type": "ai_inferred", "source_refs": []}],
            "missing_information": ["Loaded hourly rate"], "clarifying_questions": []} | over


def cost_item(name, **over) -> dict:
    return {"name": name, "cost_type": "one_time", "cost_method": "fixed", "category": "development", "amount": "120000", "start_month": 0,
            "confidence": "medium", "evidence_type": "ai_inferred", "rationale": "Typical build effort for this scope.", "source_refs": [],
            "uncertainty_low_rate": "0.8", "uncertainty_high_rate": "1.3"} | over


def cost_out(input_id=None, **over) -> dict:
    refs = [{"type": "case_input", "id": input_id}] if input_id else []
    return {"cost_items": [
        cost_item("Implementation"),
        cost_item("Run and support", cost_type="recurring", category="support_maintenance", amount="4000", frequency="monthly", start_month=1),
        cost_item("LLM usage", cost_type="recurring", cost_method="volume_x_unit", category="llm_usage", amount=None, unit_cost="0.35",
                  unit_label="case", volume_input_key="monthly_volume", volume_ramp_months=3, frequency="monthly", start_month=1, source_refs=refs)],
        "assumptions": [{"statement": "Usage ramps over three months.", "category": "adoption", "impact_level": "medium", "confidence": "medium",
                         "evidence_type": "ai_inferred", "source_refs": []}],
        "missing_information": ["Confirm the implementation estimate with the vendor quote."], "duplicates_skipped": []} | over


def benefit_item(name="Invoice triage time", **over) -> dict:
    return {"name": name, "benefit_type": "time_saving", "calc_method": "time_x_rate", "volume_input_key": "monthly_volume",
            "quantity_saved_per_unit": "15", "value_per_unit": "40", "realisation_rate": "0.7", "ramp_months": 3, "start_month": 1,
            "include_in_roi": True, "confidence": "medium", "evidence_type": "ai_inferred", "rationale": "Triage time per invoice drops.", "source_refs": [],
            "uncertainty_low_rate": "0.7", "uncertainty_high_rate": "1.2"} | over


def benefit_out(**over) -> dict:
    return {"benefit_items": [benefit_item()], "overlap_warnings": [], "assumptions": [], "missing_information": ["Confirm minutes saved per invoice."]} | over


def risk_out(cost_id, benefit_id, **over) -> dict:
    return {"risks": [{"title": "Low adoption", "description": "Staff keep triaging manually.", "category": "adoption", "likelihood": "medium", "impact": "high",
                       "affected_driver_refs": [{"type": "benefit_item", "id": benefit_id}], "mitigation": "Training and champions.", "source_refs": []},
                      {"title": "Cost overrun", "description": "Build takes longer.", "category": "delivery", "likelihood": "medium", "impact": "medium",
                       "affected_driver_refs": [{"type": "cost_item", "id": cost_id}], "mitigation": "Fixed-scope phases.", "source_refs": []}],
            "scenarios": [
                {"kind": "worst", "rationale": "Adoption stalls and the build overruns.", "adjustments": [
                    {"target_type": "global", "parameter": "benefit_multiplier", "value": "0.5", "rationale": "Low adoption"},
                    {"target_type": "global", "parameter": "cost_multiplier", "value": "1.3", "rationale": "Overrun"},
                    {"target_type": "global", "parameter": "delay_months", "value": "3", "rationale": "Late go-live"}]},
                {"kind": "best", "rationale": "Strong adoption.", "adjustments": [
                    {"target_type": "global", "parameter": "benefit_multiplier", "value": "1.1", "rationale": "Champions"}]}],
            "sensitivity_drivers": [{"driver_type": "benefit_item", "driver_id": benefit_id, "parameter": "volume", "why": "Volume is uncertain"},
                                    {"driver_type": "global", "parameter": "delay_months", "why": "Go-live timing"}],
            "observations": ["Benefits depend on a single driver."]} | over


def builder_out(user_prompt: str) -> dict:
    """A valid Output Builder answer built from the prompt's own facts (limitation codes depend on the case state)."""
    facts = snapshot_of(user_prompt)["verdict_facts"]
    sections = [{"key": k, "title": k.replace("_", " ").title(), "paragraphs": [f"{k} text."], "bullets": []}
                for k in ("executive_summary", "objectives", "scope", "costs", "benefits", "scenarios", "risks", "assumptions", "recommendation")]
    sections[0]["paragraphs"] = ["Expected ROI is {{expected.roi}} with payback in {{expected.payback_months}}."]
    sections[5]["paragraphs"] = ["Worst case net benefit is {{worst.net_benefit}}; best case is {{best.net_benefit}}."]
    return {"sections": sections,
            "recommendation": {"verdict": "proceed_with_conditions", "conditions": ["Confirm AI-estimated amounts"], "rationale": "Expected net benefit is {{expected.net_benefit}}."},
            "limitations": ["Some inputs are AI estimates."] if facts["limitation_triggers"] else [], "limitation_codes": facts["limitation_triggers"],
            "placeholders_used": ["expected.roi", "expected.payback_months", "worst.net_benefit", "best.net_benefit", "expected.net_benefit"]}


# ------------------------------------------------------------------ API shortcuts
def post_run(client, case_id, agent, expected=None):
    return client.post(url(case_id, "/agent-runs"), json={"agent": agent, "expected_revision": expected or rev(client, case_id)})


def accept_all(client, case_id, collection):
    items = client.get(url(case_id, f"/{collection}")).json()["items"]
    decisions = [{"id": i["id"], "status": "accepted"} for i in items if i["status"] == "proposed"]
    if decisions:
        r = client.post(url(case_id, f"/{collection}/review"), json={"decisions": decisions, "expected_revision": rev(client, case_id)})
        assert r.status_code == 200, r.text
    return decisions


def modelled_case(client, fake_llm):
    """Case with volume input and the worked-example costs and benefit accepted through the normal review path."""
    case, vol = case_with_volume(client)
    cid = case["id"]
    fake_llm.script("cost_modeller", cost_out(vol["id"]))
    run = post_run(client, cid, "cost_modeller").json()
    assert client.get(f"/api/agent-runs/{run['id']}").json()["status"] == "succeeded"
    assert client.post(f"/api/agent-runs/{run['id']}/apply", json={}).status_code == 200
    fake_llm.script("benefit_modeller", benefit_out())
    run = post_run(client, cid, "benefit_modeller").json()
    assert client.post(f"/api/agent-runs/{run['id']}/apply", json={}).status_code == 200
    accept_all(client, cid, "cost-items")
    accept_all(client, cid, "benefit-items")
    return case, vol
