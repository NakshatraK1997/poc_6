"""Typed contracts of the five agents (agent-design.md sections 3-7).

Outputs are parsed as one JSON object and validated here (types, ranges, enumerations, no unknown fields) before the
semantic rules in app/agents run. Agents emit PARAMETERS only: any field that is not declared (for example a total,
ROI or payback) makes the answer invalid because every model forbids extra fields.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import enums as E
from app.models.schemas import (
    BenefitItemBody, CostItemBody, Key, Label100, LongText, Name, SourceRefs, _lit,
)

Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
Line = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Lines = Annotated[list[Line], Field(max_length=30)]

VERDICTS = ("proceed", "proceed_with_conditions", "do_not_proceed", "insufficient_data")
LIMITATION_CODES = ("ai_estimates", "unvalidated_assumptions", "pending_proposals", "low_confidence", "engine_warnings")
SENSITIVITY_PARAMETERS = ("volume", "value_per_unit", "quantity_saved", "realisation_rate", "amount", "unit_cost", "delay_months")
REQUIRED_SECTIONS = ("executive_summary", "objectives", "scope", "costs", "benefits", "scenarios", "risks", "assumptions", "recommendation")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ shared
class AssumptionProposal(_Strict):
    statement: Text
    category: _lit(E.ASSUMPTION_CATEGORIES)  # type: ignore[valid-type]
    impact_level: _lit(E.IMPACT_LEVELS)  # type: ignore[valid-type]
    confidence: _lit(E.CONFIDENCES)  # type: ignore[valid-type]
    evidence_type: _lit(E.EVIDENCE_TYPES)  # type: ignore[valid-type]
    source_refs: SourceRefs = Field(default_factory=list)


# ------------------------------------------------------------------ 1 Scoper
class RequiredInput(_Strict):
    key: Key
    label: Name
    unit: Label100 | None = None
    why_needed: Text
    status: Literal["provided", "missing", "unclear"]


class ScoperOutput(_Strict):
    use_case_statement: Text
    scope_summary: Text
    out_of_scope: Lines = Field(default_factory=list)
    success_measures: Lines = Field(default_factory=list)
    affected_processes: Lines = Field(default_factory=list)
    required_inputs: Annotated[list[RequiredInput], Field(max_length=50)] = Field(default_factory=list)
    assumptions: Annotated[list[AssumptionProposal], Field(max_length=30)] = Field(default_factory=list)
    missing_information: Lines = Field(default_factory=list)
    clarifying_questions: Lines = Field(default_factory=list)


# ------------------------------------------------------------------ 2 / 3 modellers
class CostProposal(CostItemBody):
    confidence: _lit(E.CONFIDENCES)  # type: ignore[valid-type]
    evidence_type: _lit(E.EVIDENCE_TYPES)  # type: ignore[valid-type]
    rationale: Text


class CostModellerOutput(_Strict):
    cost_items: Annotated[list[CostProposal], Field(max_length=30)]
    assumptions: Annotated[list[AssumptionProposal], Field(max_length=30)] = Field(default_factory=list)
    missing_information: Lines = Field(default_factory=list)
    duplicates_skipped: Lines = Field(default_factory=list)


class BenefitProposal(BenefitItemBody):
    confidence: _lit(E.CONFIDENCES)  # type: ignore[valid-type]
    evidence_type: _lit(E.EVIDENCE_TYPES)  # type: ignore[valid-type]
    rationale: Text


class BenefitModellerOutput(_Strict):
    benefit_items: Annotated[list[BenefitProposal], Field(max_length=30)]
    overlap_warnings: Lines = Field(default_factory=list)
    assumptions: Annotated[list[AssumptionProposal], Field(max_length=30)] = Field(default_factory=list)
    missing_information: Lines = Field(default_factory=list)


# ------------------------------------------------------------------ 4 Risk & Sensitivity
class DriverRef(_Strict):
    type: Literal["cost_item", "benefit_item", "case_input", "assumption"]
    id: uuid.UUID


class RiskProposal(_Strict):
    title: Name
    description: Text
    category: _lit(E.RISK_CATEGORIES)  # type: ignore[valid-type]
    likelihood: _lit(E.IMPACT_LEVELS)  # type: ignore[valid-type]
    impact: _lit(E.IMPACT_LEVELS)  # type: ignore[valid-type]
    affected_driver_refs: Annotated[list[DriverRef], Field(max_length=20)] = Field(default_factory=list)
    mitigation: LongText | None = None
    source_refs: SourceRefs = Field(default_factory=list)


class AdjustmentProposal(_Strict):
    target_type: _lit(E.ADJUSTMENT_TARGET_TYPES)  # type: ignore[valid-type]
    target_id: uuid.UUID | None = None
    target_key: Annotated[str, StringConstraints(max_length=100)] | None = None
    parameter: _lit(E.ADJUSTMENT_PARAMETERS)  # type: ignore[valid-type]
    value: Decimal
    rationale: Text
    source_refs: SourceRefs = Field(default_factory=list)


class ScenarioProposal(_Strict):
    kind: Literal["worst", "best"]
    rationale: Text
    adjustments: Annotated[list[AdjustmentProposal], Field(min_length=1, max_length=50)]


class SensitivityDriverProposal(_Strict):
    driver_type: Literal["benefit_item", "cost_item", "global"]
    driver_id: uuid.UUID | None = None
    parameter: Literal[SENSITIVITY_PARAMETERS]  # type: ignore[valid-type]
    why: Text


class RiskSensitivityOutput(_Strict):
    risks: Annotated[list[RiskProposal], Field(max_length=30)]
    scenarios: Annotated[list[ScenarioProposal], Field(max_length=2)]
    sensitivity_drivers: Annotated[list[SensitivityDriverProposal], Field(max_length=20)] = Field(default_factory=list)
    observations: Lines = Field(default_factory=list)


# ------------------------------------------------------------------ 5 Output Builder
PlaceholderName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$", max_length=100)]


class Section(_Strict):
    key: Key
    title: Name
    paragraphs: Annotated[list[Text], Field(max_length=20)] = Field(default_factory=list)
    bullets: Annotated[list[Line], Field(max_length=30)] = Field(default_factory=list)


class Recommendation(_Strict):
    verdict: Literal[VERDICTS]  # type: ignore[valid-type]
    conditions: Lines = Field(default_factory=list)
    rationale: Text


class OutputBuilderOutput(_Strict):
    sections: Annotated[list[Section], Field(min_length=1, max_length=20)]
    recommendation: Recommendation
    limitations: Lines = Field(default_factory=list)
    limitation_codes: list[Literal[LIMITATION_CODES]] = Field(default_factory=list)  # type: ignore[valid-type]
    placeholders_used: Annotated[list[PlaceholderName], Field(max_length=200)] = Field(default_factory=list)


OUTPUT_MODELS = {
    "scoper": ScoperOutput,
    "cost_modeller": CostModellerOutput,
    "benefit_modeller": BenefitModellerOutput,
    "risk_sensitivity": RiskSensitivityOutput,
    "output_builder": OutputBuilderOutput,
}
