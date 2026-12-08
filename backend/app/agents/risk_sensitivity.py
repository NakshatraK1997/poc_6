from __future__ import annotations

from decimal import Decimal

from app.agents.base import Agent
from app.agents.common import check_source_refs
from app.agents.figures import find_literal_figures
from app.models import enums as E
from app.models.agent_io import RiskSensitivityOutput

BENEFIT_SIDE = {"benefit_multiplier", "realisation_multiplier"}
COST_SIDE = {"cost_multiplier", "one_time_cost_multiplier", "recurring_cost_multiplier"}
MONTHS = {"delay_months", "ramp_extra_months"}


def _direction(a) -> str | None:
    """'benefit' | 'cost' | 'months' | None (ambiguous: a global volume multiplier moves both sides)."""
    if a.parameter in BENEFIT_SIDE:
        return "benefit"
    if a.parameter in COST_SIDE:
        return "cost"
    if a.parameter in MONTHS:
        return "months"
    if a.target_type in ("benefit_item", "benefit_type"):
        return "benefit"
    if a.target_type in ("cost_item", "cost_category"):
        return "cost"
    return None


class RiskSensitivity(Agent):
    name = "risk_sensitivity"
    prompt_version = "risk-sensitivity-1"
    output_model = RiskSensitivityOutput
    role = """RISK AND SENSITIVITY ANALYST. Identify implementation, operational, financial and adoption risks (likelihood, impact, affected drivers,
mitigation). A high-impact risk must reference at least one driver in affected_driver_refs (ids from data.model).
Propose exactly one "worst" and one "best" scenario as adjustments over the expected case, each with a rationale tied to risks or assumptions.
Allowed parameters and targets are in data.adjustment_rules; multipliers must be >0 and <= data.adjustment_rules.multiplier_max, months whole numbers
0..data.adjustment_rules.month_max. Worst may only worsen drivers (benefit/realisation multipliers <= 1, cost multipliers >= 1, delays >= 0); best may only
improve them (benefit >= 1, cost <= 1, no delays). Do not use a global volume_multiplier (its direction is ambiguous).
Choose sensitivity_drivers only from data.sensitivity_catalogue. The deterministic engine computes every outcome: comment on data.expected_result only
qualitatively and write NO numbers in observations. Proposals are never accepted automatically."""

    def validate(self, out: RiskSensitivityOutput, snap: dict) -> list[str]:
        issues: list[str] = []
        m = snap["model"]
        cost_ids = {c["id"] for c in m["cost_items"]}
        ben_ids = {b["id"] for b in m["benefit_items"]}
        refs_ok = {"cost_item": cost_ids, "benefit_item": ben_ids, "assumption": {a["id"] for a in m["assumptions"]},
                   "case_input": {i["id"] for i in snap["inputs"]}}
        rules = snap["adjustment_rules"]
        if not out.risks:
            issues.append("risks: identify at least one risk")
        for i, r in enumerate(out.risks):
            p = f"risks[{i}]"
            for j, ref in enumerate(r.affected_driver_refs):
                if str(ref.id) not in refs_ok[ref.type]:
                    issues.append(f"{p}.affected_driver_refs[{j}]: {ref.type} {ref.id} is not in data.model")
            if r.impact == "high" and not r.affected_driver_refs:
                issues.append(f"{p}: a high-impact risk must reference at least one affected driver")
            issues += check_source_refs(r.source_refs, snap, p)
        kinds = [s.kind for s in out.scenarios]
        if sorted(kinds) != ["best", "worst"]:
            issues.append("scenarios: provide exactly one 'worst' and one 'best' scenario")
        for si, s in enumerate(out.scenarios):
            for ai, a in enumerate(s.adjustments):
                p = f"scenarios[{si}].adjustments[{ai}]"
                allowed = rules["allowed_targets"].get(a.parameter, [])
                if a.target_type not in allowed:
                    issues.append(f"{p}: {a.parameter} cannot target '{a.target_type}' (allowed: {allowed})")
                    continue
                if a.parameter in MONTHS:
                    if a.value != a.value.to_integral_value() or not (0 <= a.value <= rules["month_max"]):
                        issues.append(f"{p}.value: months must be a whole number 0..{rules['month_max']}")
                elif not (Decimal(0) < a.value <= Decimal(str(rules["multiplier_max"]))):
                    issues.append(f"{p}.value: multipliers must be > 0 and <= {rules['multiplier_max']}")
                if a.target_type == "global" and (a.target_id or a.target_key):
                    issues.append(f"{p}: a global adjustment has no target_id or target_key")
                elif a.target_type == "cost_item" and (a.target_id is None or str(a.target_id) not in cost_ids):
                    issues.append(f"{p}.target_id: not an accepted cost item")
                elif a.target_type == "benefit_item" and (a.target_id is None or str(a.target_id) not in ben_ids):
                    issues.append(f"{p}.target_id: not an accepted benefit item")
                elif a.target_type == "cost_category" and a.target_key not in E.COST_CATEGORIES:
                    issues.append(f"{p}.target_key: unknown cost category")
                elif a.target_type == "benefit_type" and a.target_key not in E.BENEFIT_TYPES:
                    issues.append(f"{p}.target_key: unknown benefit type")
                direction = _direction(a)
                if direction is None:
                    issues.append(f"{p}: a global volume_multiplier is ambiguous; target a benefit or cost instead")
                elif s.kind == "worst":
                    if (direction == "benefit" and a.value > 1) or (direction == "cost" and a.value < 1):
                        issues.append(f"{p}: the worst scenario cannot improve {a.parameter}")
                elif direction == "months" and a.value > 0:
                    issues.append(f"{p}: the best scenario cannot add delay or ramp months")
                elif (direction == "benefit" and a.value < 1) or (direction == "cost" and a.value > 1):
                    issues.append(f"{p}: the best scenario cannot worsen {a.parameter}")
                issues += check_source_refs(a.source_refs, snap, p)
        catalogue = {(d["driver_type"], d.get("driver_id"), d["parameter"]) for d in snap["sensitivity_catalogue"]}
        seen = set()
        for i, d in enumerate(out.sensitivity_drivers):
            key = (d.driver_type, str(d.driver_id) if d.driver_id else None, d.parameter)
            if key not in catalogue:
                issues.append(f"sensitivity_drivers[{i}]: {key[0]}/{key[2]} is not in data.sensitivity_catalogue")
            if key in seen:
                issues.append(f"sensitivity_drivers[{i}]: duplicate driver")
            seen.add(key)
        for t in out.observations:
            if find_literal_figures(t, snap["case"]["currency"]):
                issues.append("observations: contain numbers; write qualitative notes only")
                break
        return issues
