from __future__ import annotations

from app.agents.base import Agent
from app.agents.common import check_evidence, check_traceability, row_values
from app.models.agent_io import CostModellerOutput
from app.models.rules import cost_rules
from app.models.schemas import CostItemBody


class CostModeller(Agent):
    name = "cost_modeller"
    prompt_version = "cost-modeller-2"
    output_model = CostModellerOutput
    role = """COST MODELLER. Propose one-time costs (development, integration, data preparation, training, change management, contingency)
and recurring costs (licences, infrastructure, LLM usage, support, personnel) for the scoped use case.
Fixed cost: cost_method "fixed" with amount only. Variable cost: cost_method "volume_x_unit" with unit_cost and either volume_input_key
(must be one of data.volume_keys) or volume_per_month for recurring costs (frequency must be "monthly"), or quantity for one-time costs.
NEVER output a precomputed total for a variable cost. Months must be within data.case.horizon_months. Do not duplicate data.existing_cost_items.
Amounts without a user-supplied basis must be evidence_type "ai_inferred" and listed in missing_information so the user confirms them.
Flag commonly forgotten costs (monitoring, re-evaluation, human review time). Proposals are never accepted automatically.
PRICING SOURCES: data.reference_data lists the configured libraries (development rate cards, cloud pricing, LLM token pricing, support and maintenance).
When a price comes from a library row, use that row's value (low/expected/high set the item's uncertainty_low_rate / uncertainty_high_rate as multipliers of
the expected value), cite it in source_refs as {"type":"reference","id":<row id>}, and state the assumptions in rationale. NEVER state a price, rate or token
price from memory: when no library row fits, the amount is an unconfirmed estimate (evidence_type "ai_inferred", confidence at most medium) and the missing
reference must be listed in missing_information. Do not multiply token counts by prices yourself: propose a volume_x_unit item (unit_cost per request) and list
the token assumptions in rationale; the user confirms the unit cost with the deterministic calculator. Every item needs confidence, rationale and an estimation range."""

    def validate(self, out: CostModellerOutput, snap: dict) -> list[str]:
        issues: list[str] = []
        horizon = snap["case"]["horizon_months"]
        keys = set(snap["volume_keys"])
        existing = {(x["name"].strip().lower(), x["category"]) for x in snap["existing_cost_items"] if x["status"] == "accepted"}  # unreviewed proposals are superseded by a new run
        if len(snap["existing_cost_items"]) + len(out.cost_items) > 200:
            issues.append("cost_items: the case would exceed 200 cost items")
        seen: set[tuple[str, str]] = set()
        for i, c in enumerate(out.cost_items):
            p = f"cost_items[{i}]"
            for r in cost_rules(row_values(c, CostItemBody.model_fields), "accepted"):
                issues.append(f"{p}.{r['path']}: {r['message']}")
            if c.start_month > horizon or (c.end_month is not None and c.end_month > horizon):
                issues.append(f"{p}: months must be within the horizon of {horizon} months")
            if c.volume_input_key and c.volume_input_key not in keys:
                issues.append(f"{p}.volume_input_key: '{c.volume_input_key}' is not an accepted per-month volume input (allowed: {sorted(keys)})")
            ident = (c.name.strip().lower(), c.category)
            if ident in existing:
                issues.append(f"{p}: '{c.name}' duplicates an existing cost item; skip it and list it in duplicates_skipped")
            if ident in seen:
                issues.append(f"{p}: '{c.name}' appears twice in this answer")
            seen.add(ident)
            issues += check_evidence(c, snap, p)
            issues += check_traceability(c, snap, p)
        for i, a in enumerate(out.assumptions):
            issues += check_evidence(a, snap, f"assumptions[{i}]")
        if any(c.evidence_type == "ai_inferred" for c in out.cost_items) and not out.missing_information:
            issues.append("missing_information: list what the user must confirm for the ai_inferred amounts")
        return issues
