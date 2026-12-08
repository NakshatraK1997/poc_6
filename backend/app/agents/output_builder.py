from __future__ import annotations

from decimal import Decimal

from app.agents.base import Agent
from app.agents.figures import find_literal_figures, placeholders_in
from app.models.agent_io import REQUIRED_SECTIONS, OutputBuilderOutput


def _texts(out: OutputBuilderOutput) -> list[str]:
    t = [x for s in out.sections for x in (*s.paragraphs, *s.bullets)]
    return t + [*out.recommendation.conditions, out.recommendation.rationale, *out.limitations]


def verdict_problem(verdict: str, conditions: list, facts: dict) -> str | None:
    """Deterministic consistency rule between the recommendation and the engine results."""
    exp_net = Decimal(facts["expected_net_benefit"])
    exp_roi = None if facts["expected_roi"] is None else Decimal(facts["expected_roi"])
    worst_net = None if facts["worst_net_benefit"] is None else Decimal(facts["worst_net_benefit"])
    if verdict == "proceed":
        if exp_net <= 0 or (exp_roi is not None and exp_roi <= 0):
            return "verdict 'proceed' contradicts the results: the expected net benefit is not positive"
        if not conditions and ((worst_net is not None and worst_net < 0) or facts["worst_payback_status"] == "not_reached"):
            return "verdict 'proceed' needs conditions because the worst case is loss-making or never pays back; use proceed_with_conditions"
    if verdict == "proceed_with_conditions" and exp_net <= 0:
        return "verdict 'proceed_with_conditions' contradicts the results: the expected net benefit is not positive"
    if verdict == "do_not_proceed" and exp_net > 0 and worst_net is not None and worst_net >= 0:
        return "verdict 'do_not_proceed' contradicts the results: expected and worst cases both have a positive net benefit"
    return None


class OutputBuilder(Agent):
    name = "output_builder"
    prompt_version = "output-builder-1"
    output_model = OutputBuilderOutput
    role = """OUTPUT BUILDER. Write the structured business-case narrative from the validated model and the engine results in the data.
Sections (keys, all required): executive_summary, objectives, scope, costs, benefits, scenarios, risks, assumptions, recommendation (sensitivity optional).
FIGURES: never write a financial figure, percentage or amount yourself, and never compute ROI, payback or NPV. Refer to every figure with a placeholder
from data.placeholders, written like {{expected.roi}}. Plain integers below 100 and years are allowed; everything else must be a placeholder.
List every placeholder you used in placeholders_used. recommendation.verdict must be consistent with data.verdict_facts (proceed is impossible when the
expected net benefit is not positive). Include limitations; limitation_codes must contain every code in data.verdict_facts.limitation_triggers.
Describe proposed-but-unaccepted items as such. Do not invent facts that are not in the data."""

    def validate(self, out: OutputBuilderOutput, snap: dict) -> list[str]:
        issues: list[str] = []
        keys = [s.key for s in out.sections]
        for k in REQUIRED_SECTIONS:
            if k not in keys:
                issues.append(f"sections: missing required section '{k}'")
        if len(set(keys)) != len(keys):
            issues.append("sections: duplicate keys")
        for s in out.sections:
            if not s.paragraphs and not s.bullets:
                issues.append(f"sections.{s.key}: has no paragraphs or bullets")
        known = set(snap["placeholders"])
        used: set[str] = set()
        for t in _texts(out):
            for ph in placeholders_in(t):
                used.add(ph)
                if ph not in known:
                    issues.append(f"placeholder {{{{{ph}}}}} does not exist; use only names from data.placeholders")
            bad = find_literal_figures(t, snap["case"]["currency"])
            if bad:
                issues.append(f"literal figure '{bad[0]}' in narrative; use a placeholder or describe it without numbers")
        if set(out.placeholders_used) != used:
            issues.append("placeholders_used must list exactly the placeholders used in the text")
        facts = snap["verdict_facts"]
        problem = verdict_problem(out.recommendation.verdict, out.recommendation.conditions, facts)
        if problem:
            issues.append(problem)
        missing = [c for c in facts["limitation_triggers"] if c not in out.limitation_codes]
        if missing:
            issues.append(f"limitation_codes: missing {missing}; add them and describe each in limitations")
        if facts["limitation_triggers"] and not out.limitations:
            issues.append("limitations: describe the limitations that apply")
        return list(dict.fromkeys(issues))
