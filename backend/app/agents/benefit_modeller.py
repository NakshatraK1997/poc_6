from __future__ import annotations

from decimal import Decimal

from app.agents.base import Agent
from app.agents.common import check_evidence, check_traceability, row_values
from app.models.agent_io import BenefitModellerOutput
from app.models.rules import benefit_rules
from app.models.schemas import BenefitItemBody


def _signature(b) -> tuple:
    g = lambda k: b[k] if isinstance(b, dict) else getattr(b, k)  # noqa: E731
    return (g("benefit_type"), g("calc_method"), g("volume_input_key"), _d(g("volume_per_month")), _d(g("quantity_saved_per_unit")),
            _d(g("value_per_unit")), _d(g("fixed_monthly_amount")))


def _d(v):
    return None if v is None else Decimal(str(v)).normalize()


class BenefitModeller(Agent):
    name = "benefit_modeller"
    prompt_version = "benefit-modeller-2"
    output_model = BenefitModellerOutput
    role = """BENEFIT MODELLER. Identify measurable productivity, operational and financial benefits as calculation drivers:
volume (volume_input_key from data.volume_keys, or volume_per_month), quantity_saved_per_unit (minutes for time_x_rate), value_per_unit
(currency per hour for time_x_rate), realisation_rate (capture rate, 0-1), ramp_months, start_month (>=1, within the horizon) and include_in_roi
(false = capacity benefit). Methods: time_x_rate, unit_saving, fixed_monthly. NEVER output a monetary total.
Prevent double counting: the same saving must not appear in two items; list suspected overlaps in overlap_warnings and do not duplicate
data.existing_benefit_items. Do not put high confidence on a benefit whose parameters are all ai_inferred. Proposals are never accepted automatically.
BENCHMARKS: data.reference_data lists the configured benchmark libraries (industry productivity, time saving, error reduction, revenue improvement). Express
every benefit as a RANGE: use the library row's low/expected/high (or your stated assumption) to set uncertainty_low_rate / uncertainty_high_rate as multipliers
of the expected value. When a parameter comes from a library row, use its expected value, cite it in source_refs as {"type":"reference","id":<row id>} and state
the assumptions in rationale. NEVER state a benchmark, percentage or rate from memory: when no library row fits, mark it evidence_type "ai_inferred" (confidence
at most medium) and list the missing benchmark in missing_information. Revenue upside is never included in ROI unless the user supplied the figure (include_in_roi false)."""

    def validate(self, out: BenefitModellerOutput, snap: dict) -> list[str]:
        issues: list[str] = []
        horizon = snap["case"]["horizon_months"]
        keys = set(snap["volume_keys"])
        cap = snap["limits"].get("benefit_realisation_cap")
        existing = [x for x in snap["existing_benefit_items"] if x["status"] == "accepted"]  # unreviewed proposals are superseded by a new run
        names = {x["name"].strip().lower() for x in existing}
        sigs = {_signature(x) for x in existing}
        if len(snap["existing_benefit_items"]) + len(out.benefit_items) > 200:
            issues.append("benefit_items: the case would exceed 200 benefit items")
        seen_names: set[str] = set()
        seen_sigs: set[tuple] = set()
        time_by_volume: dict[str, int] = {}
        for i, b in enumerate(out.benefit_items):
            p = f"benefit_items[{i}]"
            for r in benefit_rules(row_values(b, BenefitItemBody.model_fields), "accepted"):
                issues.append(f"{p}.{r['path']}: {r['message']}")
            if b.start_month > horizon or (b.end_month is not None and b.end_month > horizon):
                issues.append(f"{p}: months must be within the horizon of {horizon} months")
            if b.volume_input_key and b.volume_input_key not in keys:
                issues.append(f"{p}.volume_input_key: '{b.volume_input_key}' is not an accepted per-month volume input (allowed: {sorted(keys)})")
            if cap is not None and b.benefit_type == "time_saving" and b.realisation_rate > Decimal(str(cap)):
                issues.append(f"{p}.realisation_rate: above the configured cap of {cap} for time-saving benefits")
            name = b.name.strip().lower()
            if name in names or name in seen_names:
                issues.append(f"{p}: '{b.name}' duplicates another benefit; the same saving must not be counted twice")
            seen_names.add(name)
            sig = _signature(b)
            if sig in sigs or sig in seen_sigs:
                issues.append(f"{p}: same drivers as another benefit - possible double counting")
            seen_sigs.add(sig)
            if b.benefit_type == "time_saving" and b.volume_input_key and b.include_in_roi:
                time_by_volume[b.volume_input_key] = time_by_volume.get(b.volume_input_key, 0) + 1
            issues += check_evidence(b, snap, p)
            issues += check_traceability(b, snap, p)
            if b.benefit_type == "revenue_uplift" and b.include_in_roi and b.evidence_type == "ai_inferred":
                issues.append(f"{p}: an AI-inferred revenue upside must be a capacity benefit (include_in_roi false) until a user supplies the figure")
        if any(n > 1 for n in time_by_volume.values()) and not out.overlap_warnings:
            issues.append("overlap_warnings: several time-saving benefits share one volume input; state why they do not overlap or fix them")
        for i, a in enumerate(out.assumptions):
            issues += check_evidence(a, snap, f"assumptions[{i}]")
        return issues
