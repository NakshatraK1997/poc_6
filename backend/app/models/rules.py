"""Cross-field rules for model rows (database-design.md 2.3-2.5, financial-model.md 9.2).

They run on the complete row (so PATCH validates the merged result). "Completeness" rules apply only
to rows with status 'accepted' (proposals may be incomplete); range, enumeration and evidence rules
always apply. Mirrors the CHECK constraints in the migrations.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

Issue = dict[str, str]


def _issue(code: str, message: str, path: str) -> Issue:
    return {"severity": "error", "code": code, "message": message, "path": path}


def _common(v: dict[str, Any]) -> list[Issue]:
    out: list[Issue] = []
    low, high = v.get("uncertainty_low_rate"), v.get("uncertainty_high_rate")
    if (low is None) != (high is None):
        out.append(_issue("value.out_of_range", "uncertainty_low_rate and uncertainty_high_rate must be set together", "uncertainty_low_rate"))
    elif low is not None and not (Decimal(0) < low <= Decimal(1) <= high <= Decimal(5)):
        out.append(_issue("value.out_of_range", "uncertainty multipliers must satisfy 0 < low <= 1 <= high <= 5", "uncertainty_low_rate"))
    if v.get("end_month") is not None and v["end_month"] < v["start_month"]:
        out.append(_issue("value.out_of_range", "end_month must be >= start_month", "end_month"))
    if v.get("evidence_type") == "document_supported" and not v.get("source_refs"):
        out.append(_issue("evidence.source_required", "document_supported evidence needs at least one source reference", "source_refs"))
    return out


def cost_rules(v: dict[str, Any], status: str) -> list[Issue]:
    out = _common(v)
    if status != "accepted":
        return out
    recurring, variable = v["cost_type"] == "recurring", v["cost_method"] == "volume_x_unit"
    if recurring and v.get("frequency") is None:
        out.append(_issue("cost.frequency_required", "a recurring cost needs a frequency", "frequency"))
    if not recurring and v.get("frequency") is not None:
        out.append(_issue("cost.frequency_not_allowed", "a one-time cost has no frequency", "frequency"))
    if not recurring and v.get("end_month") is not None:
        out.append(_issue("cost.end_month_not_allowed", "a one-time cost cannot have an end_month", "end_month"))
    if not variable:
        if v.get("amount") is None:
            out.append(_issue("cost.amount_required", "a fixed cost needs an amount", "amount"))
        for f in ("unit_cost", "volume_per_month", "volume_input_key", "quantity"):
            if v.get(f) is not None:
                out.append(_issue("cost.fixed_has_variable_fields", f"a fixed cost cannot set {f}", f))
        return out
    if v.get("unit_cost") is None:
        out.append(_issue("cost.unit_cost_required", "a variable cost needs a unit_cost", "unit_cost"))
    if v.get("amount") is not None:
        out.append(_issue("cost.variable_has_amount", "a variable cost cannot set amount", "amount"))
    if recurring:
        if v.get("frequency") not in (None, "monthly"):
            out.append(_issue("cost.variable_frequency", "a recurring variable cost must have frequency 'monthly'", "frequency"))
        if v.get("quantity") is not None:
            out.append(_issue("cost.recurring_has_quantity", "a recurring variable cost uses a monthly volume, not a quantity", "quantity"))
        if v.get("volume_per_month") is None and v.get("volume_input_key") is None:
            out.append(_issue("cost.volume_required", "a recurring variable cost needs volume_per_month or volume_input_key", "volume_per_month"))
    else:
        if v.get("quantity") is None:
            out.append(_issue("cost.quantity_required", "a one-time variable cost needs a quantity", "quantity"))
        if v.get("volume_per_month") is not None or v.get("volume_input_key") is not None:
            out.append(_issue("cost.one_time_has_volume", "a one-time variable cost uses quantity, not a monthly volume", "volume_per_month"))
        if v.get("volume_ramp_months"):
            out.append(_issue("cost.one_time_has_ramp", "a one-time cost has no volume ramp", "volume_ramp_months"))
    return out


def benefit_rules(v: dict[str, Any], status: str) -> list[Issue]:
    out = _common(v)
    if status != "accepted":
        return out
    if v["calc_method"] == "fixed_monthly":
        if v.get("fixed_monthly_amount") is None:
            out.append(_issue("benefit.missing_amount", "a fixed_monthly benefit needs fixed_monthly_amount", "fixed_monthly_amount"))
        return out
    if v.get("volume_per_month") is None and v.get("volume_input_key") is None:
        out.append(_issue("benefit.missing_volume", "benefit has no volume (volume_per_month or volume_input_key)", "volume_per_month"))
    if v.get("quantity_saved_per_unit") is None:
        out.append(_issue("benefit.missing_quantity", "benefit needs quantity_saved_per_unit", "quantity_saved_per_unit"))
    if v.get("value_per_unit") is None:
        out.append(_issue("benefit.missing_value", "benefit needs value_per_unit", "value_per_unit"))
    return out


def input_rules(v: dict[str, Any], status: str) -> list[Issue]:
    out: list[Issue] = []
    num = v.get("value_numeric")
    if num is None and v.get("value_text") is None:
        out.append(_issue("input.value_required", "an input needs value_numeric or value_text", "value_numeric"))
    if num is not None and v["category"] in ("volume", "current_cost") and not (Decimal(0) <= num <= Decimal(10) ** 9):
        out.append(_issue("value.out_of_range", f"{v['category']} values must be between 0 and 1,000,000,000", "value_numeric"))
    return out


def assumption_rules(v: dict[str, Any], status: str) -> list[Issue]:
    if (v.get("linked_entity_type") is None) != (v.get("linked_entity_id") is None):
        return [_issue("assumption.link_incomplete", "linked_entity_type and linked_entity_id must be set together", "linked_entity_id")]
    return []


RULES = {"inputs": input_rules, "cost-items": cost_rules, "benefit-items": benefit_rules, "assumptions": assumption_rules}
