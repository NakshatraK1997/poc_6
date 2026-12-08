from __future__ import annotations

from app.agents.base import Agent
from app.agents.common import check_evidence
from app.agents.figures import find_result_claims
from app.models.agent_io import ScoperOutput


class Scoper(Agent):
    name = "scoper"
    prompt_version = "scoper-1"
    output_model = ScoperOutput
    role = """SCOPER. Turn the use case description and accepted inputs into a crisp use-case statement, scope summary, out-of-scope list,
success measures and affected processes. List the inputs a business case needs (volumes, rates, current costs) and mark each as provided,
missing or unclear. A key may be "provided" only if it exists in data.inputs. Draft assumptions (each with category, impact, confidence,
evidence). Ask clarifying_questions instead of assuming when information is missing. Do not state any ROI, payback or totals."""

    def validate(self, out: ScoperOutput, snap: dict) -> list[str]:
        issues: list[str] = []
        input_keys = {i["key"] for i in snap["inputs"]}
        seen: set[str] = set()
        for i, r in enumerate(out.required_inputs):
            if r.key in seen:
                issues.append(f"required_inputs[{i}]: duplicate key '{r.key}'")
            seen.add(r.key)
            if r.status == "provided" and r.key not in input_keys:
                issues.append(f"required_inputs[{i}]: '{r.key}' is marked provided but is not among the case inputs; use missing or unclear")
        for i, a in enumerate(out.assumptions):
            issues += check_evidence(a, snap, f"assumptions[{i}]")
        texts = [out.use_case_statement, out.scope_summary, *out.out_of_scope, *out.success_measures, *out.missing_information]
        for t in texts:
            if find_result_claims(t):
                issues.append(f"a number is presented as a result ('{find_result_claims(t)[0]}'); agents must not state results")
                break
        return issues
