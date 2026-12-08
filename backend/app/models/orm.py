"""SQLAlchemy models for the tables Stage 2 reads and writes. All live in schema poc6.

The database (supabase/migrations) owns constraints; these classes only map columns. Tables that
Stage 2 does not touch (agent runs, imports, analyses, ...) are reached with schema-qualified SQL.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, SmallInteger, String, Table, Text, Uuid, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "poc6"


class Base(DeclarativeBase):
    pass


# Referenced by provenance foreign keys. Declared with their key columns only: Stage 2 never maps these
# tables as entities; the service layer reads them with schema-qualified SQL for same-case checks.
Table("poc_import_items", Base.metadata, Column("id", Uuid, primary_key=True), Column("import_id", Uuid, nullable=False), schema=SCHEMA)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _ts(update: bool = False):
    kw = {"onupdate": func.now()} if update else {}
    return mapped_column(DateTime(timezone=True), server_default=func.now(), **kw)


class BusinessCase(Base):
    __tablename__ = "business_cases"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    title: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="draft")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    currency: Mapped[str] = mapped_column(String(3))
    horizon_months: Mapped[int] = mapped_column(SmallInteger, default=36)
    discount_rate_annual: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    company_name: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    use_case_title: Mapped[str | None] = mapped_column(Text)
    use_case_description: Mapped[str | None] = mapped_column(Text)
    scope_summary: Mapped[str | None] = mapped_column(Text)
    out_of_scope: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class _Provenance:
    """Columns shared by every table that can hold agent or imported proposals (database-design.md 2.0)."""
    source_type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="accepted")
    import_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.poc_import_items.id", ondelete="SET NULL"))
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.agent_runs.id", ondelete="SET NULL"))
    source_refs: Mapped[list] = mapped_column(JSONB, default=list)
    user_edited: Mapped[bool] = mapped_column(Boolean, default=False)


class CaseInput(Base, _Provenance):
    __tablename__ = "case_inputs"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    value_numeric: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    value_text: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class CostItem(Base, _Provenance):
    __tablename__ = "cost_items"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    cost_type: Mapped[str] = mapped_column(Text)
    cost_method: Mapped[str] = mapped_column(Text, default="fixed")
    category: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit_label: Mapped[str | None] = mapped_column(Text)
    volume_per_month: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    volume_input_key: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    volume_ramp_months: Mapped[int] = mapped_column(SmallInteger, default=0)
    frequency: Mapped[str | None] = mapped_column(Text)
    start_month: Mapped[int] = mapped_column(SmallInteger, default=0)
    end_month: Mapped[int | None] = mapped_column(SmallInteger)
    annual_escalation_rate: Mapped[Decimal] = mapped_column(Numeric(9, 6), default=Decimal(0))
    uncertainty_low_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    uncertainty_high_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    confidence: Mapped[str | None] = mapped_column(Text)
    evidence_type: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class BenefitItem(Base, _Provenance):
    __tablename__ = "benefit_items"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    benefit_type: Mapped[str] = mapped_column(Text)
    calc_method: Mapped[str] = mapped_column(Text)
    volume_per_month: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    volume_input_key: Mapped[str | None] = mapped_column(Text)
    quantity_saved_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    value_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    fixed_monthly_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    realisation_rate: Mapped[Decimal] = mapped_column(Numeric(9, 6), default=Decimal(1))
    ramp_months: Mapped[int] = mapped_column(SmallInteger, default=0)
    start_month: Mapped[int] = mapped_column(SmallInteger, default=1)
    end_month: Mapped[int | None] = mapped_column(SmallInteger)
    include_in_roi: Mapped[bool] = mapped_column(Boolean, default=True)
    uncertainty_low_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    uncertainty_high_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    confidence: Mapped[str | None] = mapped_column(Text)
    evidence_type: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class Assumption(Base, _Provenance):
    __tablename__ = "assumptions"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    statement: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    linked_entity_type: Mapped[str | None] = mapped_column(Text)
    linked_entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    impact_level: Mapped[str | None] = mapped_column(Text)
    validated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class Scenario(Base, _Provenance):
    __tablename__ = "scenarios"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class ScenarioAdjustment(Base):
    __tablename__ = "scenario_adjustments"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    scenario_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.scenarios.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    target_key: Mapped[str | None] = mapped_column(Text)
    parameter: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    rationale: Mapped[str | None] = mapped_column(Text)
    source_refs: Mapped[list] = mapped_column(JSONB, default=list)


class CaseEvent(Base):
    __tablename__ = "case_events"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    revision: Mapped[int | None] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(Text)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    actor: Mapped[str | None] = mapped_column(Text)
    diff: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text)
    agents_requested: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    options: Mapped[dict | None] = mapped_column(JSONB)
    case_revision_at_start: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    requested_by: Mapped[str | None] = mapped_column(Text)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    pipeline_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.pipeline_runs.id", ondelete="SET NULL"))
    agent: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    attempt_count: Mapped[int] = mapped_column(SmallInteger, default=1)
    input_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    input_hash: Mapped[str | None] = mapped_column(Text)
    output: Mapped[dict | None] = mapped_column(JSONB)
    raw_output: Mapped[str | None] = mapped_column(Text)
    proposals_applied: Mapped[bool] = mapped_column(Boolean, default=False)
    provider: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    case_revision: Mapped[int | None] = mapped_column(Integer)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class Risk(Base, _Provenance):
    __tablename__ = "risks"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    likelihood: Mapped[str | None] = mapped_column(Text)
    impact: Mapped[str | None] = mapped_column(Text)
    affected_driver_refs: Mapped[list] = mapped_column(JSONB, default=list)
    mitigation: Mapped[str | None] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)


class FinancialAnalysis(Base):
    __tablename__ = "financial_analyses"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    case_revision: Mapped[int] = mapped_column(Integer)
    input_hash: Mapped[str] = mapped_column(Text)
    engine_version: Mapped[str] = mapped_column(Text)
    analysis_scope: Mapped[str] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSONB)
    input_snapshot: Mapped[dict] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class ScenarioResult(Base):
    __tablename__ = "scenario_results"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.financial_analyses.id", ondelete="CASCADE"))
    scenario_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.scenarios.id", ondelete="SET NULL"))
    scenario_kind: Mapped[str] = mapped_column(Text)
    scenario_name: Mapped[str] = mapped_column(Text)
    initial_investment: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    total_recurring_costs: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    total_costs: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    total_benefits: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    capacity_benefits: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal(0))
    net_benefit: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    roi: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    payback_months: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    payback_status: Mapped[str] = mapped_column(Text)
    npv: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    annual_summary: Mapped[list] = mapped_column(JSONB)


class CashflowPeriod(Base):
    __tablename__ = "cashflow_periods"
    __table_args__ = {"schema": SCHEMA}
    scenario_result_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.scenario_results.id", ondelete="CASCADE"), primary_key=True)
    period_index: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    one_time_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    recurring_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    benefit: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    capacity_benefit: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    net: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cumulative_net: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class SensitivityResult(Base):
    __tablename__ = "sensitivity_results"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.financial_analyses.id", ondelete="CASCADE"))
    driver_type: Mapped[str] = mapped_column(Text)
    driver_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    driver_label: Mapped[str] = mapped_column(Text)
    parameter: Mapped[str] = mapped_column(Text)
    low_value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    base_value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    high_value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    roi_low: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    roi_high: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    net_benefit_low: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    net_benefit_high: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    payback_low: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    payback_high: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    rank: Mapped[int | None] = mapped_column(SmallInteger)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    analysis_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.financial_analyses.id"))
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.agent_runs.id", ondelete="SET NULL"))
    case_revision: Mapped[int] = mapped_column(Integer)
    version_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="queued")
    stage: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    content: Mapped[dict | None] = mapped_column(JSONB)
    content_hash: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    formats_generated: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    storage_path: Mapped[str | None] = mapped_column(Text)
    generated_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class Approval(Base):
    """A recorded sign-off of one report. The approver name is typed by the caller and is NOT verified (see review_service.AUTHORITY)."""
    __tablename__ = "approvals"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.business_cases.id", ondelete="CASCADE"))
    case_revision: Mapped[int] = mapped_column(Integer)
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.financial_analyses.id", ondelete="SET NULL"))
    report_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey(f"{SCHEMA}.reports.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text, default="requested")
    requested_by: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_reason: Mapped[str | None] = mapped_column(Text)


class ReferenceData(Base):
    """One pricing or benchmark value with its source, assumptions, confidence and range (migration 0007). Never seeded."""
    __tablename__ = "reference_data"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = _uuid_pk()
    library: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    currency: Mapped[str | None] = mapped_column(Text)
    value_low: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    value_expected: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    value_high: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    source_name: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    source_reference: Mapped[str | None] = mapped_column(Text)
    source_date: Mapped[date | None] = mapped_column(Date)
    assumptions: Mapped[str] = mapped_column(Text)
    confidence: Mapped[str] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(Text, default="unverified")
    verified_by: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts(update=True)
