"""Pydantic v2 request and response models. Field limits come from financial-model.md section 9.3.

Request bodies reject unknown fields (no mass assignment of id, revision, source_type, ...).
Cross-field rules live in app/models/rules.py so they can run on a merged row for PATCH.
"""
from __future__ import annotations

import json
import unicodedata
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, create_model, model_validator

from app.models import enums as E


def _lit(values: tuple[str, ...]):
    return Literal[values]  # type: ignore[valid-type]


def _no_control(value: str) -> str:
    if any(unicodedata.category(ch) == "Cc" for ch in value):
        raise ValueError("control characters are not allowed")
    return value


Name = Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(_no_control)]
ShortText = Annotated[str, StringConstraints(max_length=200)]
Label100 = Annotated[str, StringConstraints(max_length=100)]
LongText = Annotated[str, StringConstraints(max_length=4000)]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]

Money = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000000"), max_digits=18, decimal_places=2)]
UnitValue = Annotated[Decimal, Field(ge=0, le=Decimal("1000000000"), max_digits=18, decimal_places=4)]
QtySaved = Annotated[Decimal, Field(ge=0, le=Decimal("1000000"), max_digits=18, decimal_places=4)]
RateFrac = Annotated[Decimal, Field(ge=0, le=1, max_digits=9, decimal_places=6)]
Multiplier = Annotated[Decimal, Field(gt=0, le=5, max_digits=9, decimal_places=6)]
InputNumber = Annotated[Decimal, Field(ge=Decimal("-100000000000000"), le=Decimal("100000000000000"), max_digits=18, decimal_places=4)]
Revision = Annotated[int, Field(strict=True, ge=1)]


def Month(lo: int, hi: int):
    return Annotated[int, Field(strict=True, ge=lo, le=hi)]


class SourceRef(BaseModel):
    """Evidence entry (database-design.md 2.0). Each serialised entry is at most 1,000 characters."""
    model_config = ConfigDict(extra="forbid")
    type: _lit(E.SOURCE_REF_TYPES)  # type: ignore[valid-type]
    id: Annotated[str, StringConstraints(max_length=200)] | None = None
    system: Annotated[str, StringConstraints(max_length=50)] | None = None
    path: Annotated[str, StringConstraints(max_length=500)] | None = None
    quote: Annotated[str, StringConstraints(max_length=500)] | None = None
    label: ShortText | None = None

    @model_validator(mode="after")
    def _entry_size(self):
        if len(json.dumps(self.model_dump(exclude_none=True), ensure_ascii=False)) > 1000:
            raise ValueError("a source reference entry may be at most 1,000 characters")
        return self


SourceRefs = Annotated[list[SourceRef], Field(max_length=20)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- business cases
class CaseCreate(_Strict):
    title: Name
    mode: _lit(E.CASE_MODES)  # type: ignore[valid-type]
    currency: Currency | None = None
    horizon_months: Month(12, 60) = 36  # type: ignore[valid-type]
    discount_rate_annual: RateFrac | None = None
    company_name: ShortText | None = None
    industry: ShortText | None = None
    use_case_title: ShortText | None = None
    use_case_description: LongText | None = None


class CasePatch(_Strict):
    expected_revision: Revision | None = None
    title: Name | None = None
    mode: _lit(E.CASE_MODES) | None = None  # type: ignore[valid-type]
    status: Literal["archived"] | None = None  # status changes only through workflow endpoints, except archiving
    currency: Currency | None = None
    horizon_months: Month(12, 60) | None = None  # type: ignore[valid-type]
    discount_rate_annual: RateFrac | None = None
    company_name: ShortText | None = None
    industry: ShortText | None = None
    use_case_title: ShortText | None = None
    use_case_description: LongText | None = None
    scope_summary: LongText | None = None
    out_of_scope: LongText | None = None


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CaseOut(_Out):
    id: uuid.UUID
    title: str
    mode: str
    status: str
    revision: int
    currency: str
    horizon_months: int
    discount_rate_annual: Decimal | None
    company_name: str | None
    industry: str | None
    use_case_title: str | None
    use_case_description: str | None
    scope_summary: str | None
    out_of_scope: str | None
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime
    analysis_stale: bool = False
    open_issues: dict | None = None  # [NEED: validation service (Stage 3) computes the error/warning counts]


class CaseSummary(_Out):
    id: uuid.UUID
    title: str
    mode: str
    status: str
    revision: int
    currency: str
    updated_at: datetime
    headline: dict | None = None


# ---------------------------------------------------------------- items: bodies (create/replace)
class InputBody(_Strict):
    category: _lit(E.INPUT_CATEGORIES)  # type: ignore[valid-type]
    key: Key
    label: Name
    value_numeric: InputNumber | None = None
    value_text: LongText | None = None
    unit: Label100 | None = None
    notes: LongText | None = None
    source_refs: SourceRefs = Field(default_factory=list)


class CostItemBody(_Strict):
    name: Name
    cost_type: _lit(E.COST_TYPES)  # type: ignore[valid-type]
    cost_method: _lit(E.COST_METHODS) = "fixed"  # type: ignore[valid-type]
    category: _lit(E.COST_CATEGORIES)  # type: ignore[valid-type]
    amount: Money | None = None
    unit_cost: UnitValue | None = None
    unit_label: Label100 | None = None
    volume_per_month: UnitValue | None = None
    volume_input_key: Key | None = None
    quantity: UnitValue | None = None
    volume_ramp_months: Month(0, 36) = 0  # type: ignore[valid-type]
    frequency: _lit(E.FREQUENCIES) | None = None  # type: ignore[valid-type]
    start_month: Month(0, 60) = 0  # type: ignore[valid-type]
    end_month: Month(0, 60) | None = None  # type: ignore[valid-type]
    annual_escalation_rate: RateFrac = Decimal(0)
    uncertainty_low_rate: Multiplier | None = None
    uncertainty_high_rate: Multiplier | None = None
    confidence: _lit(E.CONFIDENCES) | None = None  # type: ignore[valid-type]
    evidence_type: _lit(E.EVIDENCE_TYPES) | None = None  # type: ignore[valid-type]
    rationale: LongText | None = None
    source_refs: SourceRefs = Field(default_factory=list)


class BenefitItemBody(_Strict):
    name: Name
    benefit_type: _lit(E.BENEFIT_TYPES)  # type: ignore[valid-type]
    calc_method: _lit(E.CALC_METHODS)  # type: ignore[valid-type]
    volume_per_month: UnitValue | None = None
    volume_input_key: Key | None = None
    quantity_saved_per_unit: QtySaved | None = None
    value_per_unit: UnitValue | None = None
    fixed_monthly_amount: Money | None = None
    realisation_rate: RateFrac = Decimal(1)
    ramp_months: Month(0, 36) = 0  # type: ignore[valid-type]
    start_month: Month(1, 60) = 1  # type: ignore[valid-type]
    end_month: Month(1, 60) | None = None  # type: ignore[valid-type]
    include_in_roi: bool = True
    uncertainty_low_rate: Multiplier | None = None
    uncertainty_high_rate: Multiplier | None = None
    confidence: _lit(E.CONFIDENCES) | None = None  # type: ignore[valid-type]
    evidence_type: _lit(E.EVIDENCE_TYPES) | None = None  # type: ignore[valid-type]
    rationale: LongText | None = None
    source_refs: SourceRefs = Field(default_factory=list)


class AssumptionBody(_Strict):
    statement: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    category: _lit(E.ASSUMPTION_CATEGORIES) | None = None  # type: ignore[valid-type]
    linked_entity_type: _lit(E.LINKED_ENTITY_TYPES) | None = None  # type: ignore[valid-type]
    linked_entity_id: uuid.UUID | None = None
    impact_level: _lit(E.IMPACT_LEVELS) | None = None  # type: ignore[valid-type]
    validated: bool = False
    source_refs: SourceRefs = Field(default_factory=list)


BODIES = {"inputs": InputBody, "cost-items": CostItemBody, "benefit-items": BenefitItemBody, "assumptions": AssumptionBody}


def _create_model(body: type[BaseModel], name: str) -> type[BaseModel]:
    return create_model(name, __base__=body, expected_revision=(Optional[Revision], None))


def _patch_model(body: type[BaseModel], name: str) -> type[BaseModel]:
    fields = {fname: (Optional[f.rebuild_annotation()], None) for fname, f in body.model_fields.items()}
    return create_model(
        name, __base__=_Strict, expected_revision=(Optional[Revision], None),
        status=(Optional[Literal["accepted", "rejected"]], None), **fields)


def _bulk_models(body: type[BaseModel], name: str):
    item = create_model(f"{name}BulkItem", __base__=body, id=(Optional[uuid.UUID], None))
    bulk = create_model(f"{name}BulkPut", __base__=_Strict, items=(Annotated[list[item], Field(max_length=200)], ...),  # type: ignore[valid-type]
                        expected_revision=(Optional[Revision], None))
    return item, bulk


class Decision(_Strict):
    id: uuid.UUID
    status: Literal["accepted", "rejected"]


class ReviewBody(_Strict):
    decisions: Annotated[list[Decision], Field(min_length=1, max_length=200)]
    expected_revision: Revision | None = None


# ---------------------------------------------------------------- items: responses
class _ProvenanceOut(_Out):
    id: uuid.UUID
    case_id: uuid.UUID
    source_type: str
    status: str
    import_item_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    source_refs: list[dict]
    user_edited: bool
    created_at: datetime
    updated_at: datetime
    revision: int | None = None  # the case revision after the mutation (present on mutation responses)


class InputOut(_ProvenanceOut):
    category: str
    key: str
    label: str
    value_numeric: Decimal | None
    value_text: str | None
    unit: str | None
    notes: str | None


class CostItemOut(_ProvenanceOut):
    name: str
    cost_type: str
    cost_method: str
    category: str
    amount: Decimal | None
    unit_cost: Decimal | None
    unit_label: str | None
    volume_per_month: Decimal | None
    volume_input_key: str | None
    quantity: Decimal | None
    volume_ramp_months: int
    frequency: str | None
    start_month: int
    end_month: int | None
    annual_escalation_rate: Decimal
    uncertainty_low_rate: Decimal | None
    uncertainty_high_rate: Decimal | None
    confidence: str | None
    evidence_type: str | None
    rationale: str | None


class BenefitItemOut(_ProvenanceOut):
    name: str
    benefit_type: str
    calc_method: str
    volume_per_month: Decimal | None
    volume_input_key: str | None
    quantity_saved_per_unit: Decimal | None
    value_per_unit: Decimal | None
    fixed_monthly_amount: Decimal | None
    realisation_rate: Decimal
    ramp_months: int
    start_month: int
    end_month: int | None
    include_in_roi: bool
    uncertainty_low_rate: Decimal | None
    uncertainty_high_rate: Decimal | None
    confidence: str | None
    evidence_type: str | None
    rationale: str | None


class AssumptionOut(_ProvenanceOut):
    statement: str
    category: str | None
    linked_entity_type: str | None
    linked_entity_id: uuid.UUID | None
    impact_level: str | None
    validated: bool


class ScenarioAdjustmentOut(_Out):
    id: uuid.UUID
    target_type: str
    target_id: uuid.UUID | None
    target_key: str | None
    parameter: str
    value: Decimal
    rationale: str | None


class ScenarioOut(_Out):
    id: uuid.UUID
    kind: str
    name: str
    description: str | None
    rationale: str | None
    source_type: str
    status: str
    adjustments: list[ScenarioAdjustmentOut] = []
