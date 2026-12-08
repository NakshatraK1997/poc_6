from __future__ import annotations


def make_case(client, **over):
    body = {"title": "Invoice automation", "mode": "independent"} | over
    r = client.post("/api/business-cases", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def fixed_cost(rev, **over):
    return {"name": "Platform licence", "cost_type": "recurring", "category": "licence", "amount": "3000.00", "frequency": "monthly",
            "start_month": 1, "annual_escalation_rate": "0.05", "confidence": "medium", "evidence_type": "user_provided", "expected_revision": rev} | over


def variable_cost(rev, **over):
    return {"name": "LLM usage", "cost_type": "recurring", "cost_method": "volume_x_unit", "category": "llm_usage", "unit_cost": "0.3500",
            "unit_label": "case", "volume_input_key": "monthly_volume", "volume_ramp_months": 3, "frequency": "monthly", "start_month": 1,
            "confidence": "medium", "evidence_type": "ai_inferred", "expected_revision": rev} | over


def benefit(rev, **over):
    return {"name": "Invoice triage time", "benefit_type": "time_saving", "calc_method": "time_x_rate", "volume_input_key": "monthly_volume",
            "quantity_saved_per_unit": "15", "value_per_unit": "40.00", "realisation_rate": "0.7", "ramp_months": 3, "start_month": 1,
            "include_in_roi": True, "expected_revision": rev} | over


def volume_input(rev, **over):
    return {"category": "volume", "key": "monthly_volume", "label": "Monthly volume", "value_numeric": "2000", "unit": "cases/month",
            "expected_revision": rev} | over


def codes(response) -> set[str]:
    detail = response.json()["detail"]
    return {i["code"] for i in detail.get("issues", [])} | {detail["code"]}
