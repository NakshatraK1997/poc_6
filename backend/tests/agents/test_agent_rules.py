"""Semantic validators of the five agents, on hand-built snapshots (no database, no LLM)."""
from __future__ import annotations

import uuid

import pytest

from app.agents import REGISTRY
from app.agents.figures import find_literal_figures, find_result_claims
from app.agents.output_builder import verdict_problem
from app.models.agent_io import (
    BenefitModellerOutput, CostModellerOutput, OutputBuilderOutput, RiskSensitivityOutput, ScoperOutput,
)
from app.services.agent_context import adjustment_rules
from tests.agents.helpers import benefit_item, benefit_out, builder_out, cost_item, cost_out, risk_out, scoper_out

INPUT_ID, COST_ID, BEN_ID = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())


def base_snapshot(**over) -> dict:
    snap = {"case": {"horizon_months": 36, "currency": "EUR"},
            "inputs": [{"id": INPUT_ID, "key": "monthly_volume", "label": "Volume", "value": "2000", "unit": "cases/month"}],
            "volume_keys": ["monthly_volume"], "source_catalog": [{"type": "case_input", "id": INPUT_ID, "label": "Volume"},
                                                                    {"type": "user_note", "id": "use_case_description", "label": "d"}],
            "limits": {"benefit_realisation_cap": None}, "existing_cost_items": [], "existing_benefit_items": []}
    return snap | over


def check(agent, model, data, snap):
    return REGISTRY[agent].validate(model.model_validate(data), snap)


# ------------------------------------------------------------------ figures
@pytest.mark.parametrize("text", ["ROI of 85.6%", "saves $5,000", "EUR 12000 per year", "a total of 1,200", "costs 250 in total", "12.5 hours", "up to 40 percent"])
def test_literal_figures_detected(text):
    assert find_literal_figures(text, "EUR"), text


@pytest.mark.parametrize("text", ["Expected ROI is {{expected.roi}}", "Go-live in 2026", "three phases over 36 months", "Q3 rollout", "5 teams", "POC 4"])
def test_allowed_numbers(text):
    assert find_literal_figures(text, "EUR") == []


def test_result_claims():
    assert find_result_claims("ROI will be 85") and find_result_claims("payback in about 14 months")
    assert not find_result_claims("ROI is {{expected.roi}}") and not find_result_claims("Reduce handling time")


# ------------------------------------------------------------------ scoper
def test_scoper_valid():
    assert check("scoper", ScoperOutput, scoper_out(), base_snapshot()) == []


def test_scoper_provided_key_must_exist():
    out = scoper_out()
    out["required_inputs"][1]["status"] = "provided"  # loaded_hourly_rate is not a case input
    assert any("loaded_hourly_rate" in i for i in check("scoper", ScoperOutput, out, base_snapshot()))


def test_scoper_cannot_state_results_or_cite_unknown_sources():
    issues = check("scoper", ScoperOutput, scoper_out(scope_summary="The ROI will be 300% in year one"), base_snapshot())
    assert any("result" in i for i in issues)
    out = scoper_out()
    out["assumptions"][0]["source_refs"] = [{"type": "case_input", "id": str(uuid.uuid4())}]
    assert any("not in source_catalog" in i for i in check("scoper", ScoperOutput, out, base_snapshot()))


# ------------------------------------------------------------------ cost modeller
def test_cost_valid_fixed_and_variable():
    assert check("cost_modeller", CostModellerOutput, cost_out(INPUT_ID), base_snapshot()) == []


def test_cost_variable_must_use_known_monthly_volume_key():
    out = cost_out()
    out["cost_items"][2]["volume_input_key"] = "nope"
    assert any("volume_input_key" in i for i in check("cost_modeller", CostModellerOutput, out, base_snapshot()))


def test_cost_completeness_rules_from_the_database_checks_apply():
    out = cost_out()
    out["cost_items"][0]["amount"] = None  # fixed cost without amount
    out["cost_items"][1]["frequency"] = None  # recurring without frequency
    issues = check("cost_modeller", CostModellerOutput, out, base_snapshot())
    assert any("amount" in i for i in issues) and any("frequency" in i for i in issues)


def test_cost_variable_cannot_carry_precomputed_total():
    out = cost_out()
    out["cost_items"][2]["amount"] = "25200"
    assert any("variable cost cannot set amount" in i for i in check("cost_modeller", CostModellerOutput, out, base_snapshot()))


def test_cost_months_within_horizon_and_duplicates():
    out = cost_out()
    out["cost_items"][1]["start_month"] = 40
    snap = base_snapshot(existing_cost_items=[{"name": "implementation", "category": "development", "status": "accepted"}])
    issues = check("cost_modeller", CostModellerOutput, out, snap)
    assert any("horizon" in i for i in issues) and any("duplicates an existing" in i for i in issues)


def test_cost_user_provided_needs_a_citation_and_ai_inferred_needs_missing_information():
    out = cost_out()
    out["cost_items"][0]["evidence_type"] = "user_provided"
    out["missing_information"] = []
    issues = check("cost_modeller", CostModellerOutput, out, base_snapshot())
    assert any("user_provided" in i for i in issues) and any("missing_information" in i for i in issues)


def test_cost_external_or_invented_source_refs_rejected():
    out = cost_out()
    out["cost_items"][0]["source_refs"] = [{"type": "external", "label": "vendor.example"}]
    out["cost_items"][1]["source_refs"] = [{"type": "case_input", "id": str(uuid.uuid4())}]
    issues = check("cost_modeller", CostModellerOutput, out, base_snapshot())
    assert any("cannot be cited" in i for i in issues) and any("not in source_catalog" in i for i in issues)


# ------------------------------------------------------------------ benefit modeller
def test_benefit_valid():
    assert check("benefit_modeller", BenefitModellerOutput, benefit_out(), base_snapshot()) == []


def test_benefit_double_counting_is_blocked():
    out = benefit_out(benefit_items=[benefit_item(), benefit_item("Same saving, other name")])
    issues = check("benefit_modeller", BenefitModellerOutput, out, base_snapshot())
    assert any("double counting" in i for i in issues)


def test_benefit_duplicating_an_existing_item_is_blocked():
    existing = {"name": "Other", "benefit_type": "time_saving", "calc_method": "time_x_rate", "volume_input_key": "monthly_volume", "volume_per_month": None,
                "quantity_saved_per_unit": "15", "value_per_unit": "40", "fixed_monthly_amount": None, "status": "accepted"}
    issues = check("benefit_modeller", BenefitModellerOutput, benefit_out(), base_snapshot(existing_benefit_items=[existing]))
    assert any("double counting" in i for i in issues)


def test_benefit_shared_volume_requires_overlap_statement():
    out = benefit_out(benefit_items=[benefit_item(), benefit_item("Review time", quantity_saved_per_unit="5")])
    assert any("overlap_warnings" in i for i in check("benefit_modeller", BenefitModellerOutput, out, base_snapshot()))
    out["overlap_warnings"] = ["Triage and review are separate steps."]
    assert check("benefit_modeller", BenefitModellerOutput, out, base_snapshot()) == []


def test_benefit_high_confidence_ai_inferred_and_realisation_cap():
    out = benefit_out(benefit_items=[benefit_item(confidence="high", realisation_rate="0.9")])
    issues = check("benefit_modeller", BenefitModellerOutput, out, base_snapshot(limits={"benefit_realisation_cap": "0.8"}))
    assert any("high confidence" in i for i in issues) and any("cap" in i for i in issues)


def test_benefit_completeness_and_horizon():
    out = benefit_out(benefit_items=[benefit_item(value_per_unit=None, start_month=50)])
    issues = check("benefit_modeller", BenefitModellerOutput, out, base_snapshot())
    assert any("value_per_unit" in i for i in issues) and any("horizon" in i for i in issues)


# ------------------------------------------------------------------ risk & sensitivity
def risk_snapshot() -> dict:
    return base_snapshot(
        model={"cost_items": [{"id": COST_ID}], "benefit_items": [{"id": BEN_ID}], "assumptions": []}, adjustment_rules=adjustment_rules(),
        sensitivity_catalogue=[{"driver_type": "benefit_item", "driver_id": BEN_ID, "parameter": "volume"},
                               {"driver_type": "global", "driver_id": None, "parameter": "delay_months"}])


def rcheck(data):
    return check("risk_sensitivity", RiskSensitivityOutput, data, risk_snapshot())


def test_risk_valid():
    assert rcheck(risk_out(COST_ID, BEN_ID)) == []


def test_risk_worst_cannot_improve_and_best_cannot_worsen():
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"][0]["adjustments"][0]["value"] = "1.2"   # worst improves benefits
    out["scenarios"][1]["adjustments"][0]["value"] = "0.9"   # best worsens benefits
    issues = rcheck(out)
    assert any("worst scenario cannot improve" in i for i in issues) and any("best scenario cannot worsen" in i for i in issues)


def test_risk_scenario_bounds_follow_the_documented_limits():
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"][0]["adjustments"][1]["value"] = "6"      # multiplier > 5
    out["scenarios"][0]["adjustments"][2]["value"] = "25"     # delay > 24
    issues = rcheck(out)
    assert any("<= 5" in i for i in issues) and any("0..24" in i for i in issues)
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"][0]["adjustments"][0]["value"] = "0"
    assert any("> 0" in i for i in rcheck(out))


def test_risk_targets_must_exist_and_global_volume_is_ambiguous():
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"][0]["adjustments"] += [
        {"target_type": "benefit_item", "target_id": str(uuid.uuid4()), "parameter": "benefit_multiplier", "value": "0.9", "rationale": "x"},
        {"target_type": "global", "parameter": "volume_multiplier", "value": "0.9", "rationale": "x"},
        {"target_type": "cost_item", "target_id": BEN_ID, "parameter": "benefit_multiplier", "value": "0.9", "rationale": "x"}]
    issues = rcheck(out)
    assert any("not an accepted benefit item" in i for i in issues) and any("ambiguous" in i for i in issues) and any("cannot target" in i for i in issues)


def test_risk_requires_worst_and_best_and_high_impact_needs_driver():
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"] = out["scenarios"][:1]
    out["risks"][0]["affected_driver_refs"] = []
    issues = rcheck(out)
    assert any("exactly one 'worst' and one 'best'" in i for i in issues) and any("high-impact" in i for i in issues)


def test_risk_unknown_driver_ref_and_sensitivity_outside_catalogue_and_numbers_in_observations():
    out = risk_out(COST_ID, BEN_ID)
    out["risks"][0]["affected_driver_refs"] = [{"type": "benefit_item", "id": str(uuid.uuid4())}]
    out["sensitivity_drivers"] = [{"driver_type": "cost_item", "driver_id": COST_ID, "parameter": "amount", "why": "w"}]
    out["observations"] = ["Payback looks late at 14.5 months"]
    issues = rcheck(out)
    assert any("not in data.model" in i for i in issues) and any("sensitivity_catalogue" in i for i in issues) and any("numbers" in i for i in issues)


def test_risk_rejects_invented_numeric_outputs_by_schema():
    out = risk_out(COST_ID, BEN_ID)
    out["scenarios"][0]["net_benefit"] = "123"
    with pytest.raises(Exception):
        RiskSensitivityOutput.model_validate(out)


# ------------------------------------------------------------------ output builder
FACTS = {"scope": "combined", "expected_net_benefit": "226000.00", "expected_roi": "0.856061", "worst_net_benefit": "-39600.00",
         "worst_payback_status": "not_reached", "limitation_triggers": ["ai_estimates"]}


def builder_snapshot(**facts) -> dict:
    ph = ["expected.roi", "expected.payback_months", "worst.net_benefit", "best.net_benefit", "expected.net_benefit"]
    return base_snapshot(placeholders=ph, verdict_facts={**FACTS, **facts})


def bcheck(data, **facts):
    return check("output_builder", OutputBuilderOutput, data, builder_snapshot(**facts))


def prompt_for(snap) -> str:
    import json
    return "x\n<<<DATA\n" + json.dumps(snap) + "\nDATA>>>"


def good_builder(**over):
    return builder_out(prompt_for(builder_snapshot())) | over


def test_builder_valid():
    assert bcheck(good_builder()) == []


def test_builder_rejects_literal_figures_and_unknown_placeholders():
    out = good_builder()
    out["sections"][0]["paragraphs"] = ["ROI is 85.6% and cost is $264,000 and {{expected.irr}}"]
    issues = bcheck(out)
    assert any("literal figure" in i for i in issues) and any("irr" in i for i in issues)


def test_builder_placeholders_used_must_match_text():
    assert any("placeholders_used" in i for i in bcheck(good_builder(placeholders_used=["expected.roi"])))


def test_builder_required_sections():
    out = good_builder()
    out["sections"] = out["sections"][:-2]
    assert any("missing required section" in i for i in bcheck(out))


def test_builder_limitation_codes_must_cover_triggers():
    assert any("limitation_codes" in i for i in bcheck(good_builder(limitation_codes=[], limitations=[])))


@pytest.mark.parametrize("verdict,conditions,facts,problem", [
    ("proceed", ["c"], {"expected_net_benefit": "-1.00"}, True),          # proceed with negative expected net benefit
    ("proceed", [], {}, True),                                              # proceed without conditions though worst case loses money
    ("proceed", ["c"], {}, False),
    ("proceed_with_conditions", ["c"], {"expected_net_benefit": "0.00"}, True),
    ("do_not_proceed", [], {"worst_net_benefit": "10.00"}, True),          # everything positive
    ("do_not_proceed", [], {}, False),
    ("insufficient_data", [], {}, False),
])
def test_verdict_consistency_rule(verdict, conditions, facts, problem):
    assert (verdict_problem(verdict, conditions, {**FACTS, **facts}) is not None) is problem


def test_builder_verdict_contradiction_is_a_validation_issue():
    out = good_builder()
    out["recommendation"]["verdict"] = "proceed"
    out["recommendation"]["conditions"] = []
    assert any("verdict" in i for i in bcheck(out))
