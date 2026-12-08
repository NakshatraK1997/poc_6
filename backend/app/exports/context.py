"""Everything an export needs, read from the database for ONE report: stored content, the analysis it was built from and its stored results."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exports.engine_input import from_snapshot
from app.errors import conflict
from app.finance.types import EngineInput
from app.models.orm import (
    Approval, Assumption, BenefitItem, BusinessCase, CashflowPeriod, CostItem, FinancialAnalysis, ReferenceData, Report, Risk, ScenarioResult, SensitivityResult,
)
from app.services import analysis_service as an

DRAFT_NOTICE = "DRAFT - for internal review. Not approved for client delivery: no sign-off has been recorded."
UNVERIFIED_NOTE = "Approver name entered by the user; not verified by login."


@dataclass
class ExportContext:
    report: Report
    content: dict[str, Any]
    case: BusinessCase
    analysis: FinancialAnalysis
    results: list[ScenarioResult]
    cashflow: dict[uuid.UUID, list[CashflowPeriod]]
    sensitivity: list[SensitivityResult]
    engine_input: EngineInput
    costs: list[CostItem]
    benefits: list[BenefitItem]
    assumptions: list[Assumption]
    risks: list[Risk]
    references: dict[str, ReferenceData] = field(default_factory=dict)
    approval: Approval | None = None

    @property
    def currency(self) -> str:
        return self.case.currency

    @property
    def expected(self) -> ScenarioResult:
        return next(r for r in self.results if r.scenario_kind == "expected")

    @property
    def is_final(self) -> bool:
        return self.report.status == "final"

    @property
    def notice(self) -> str:
        """The label every export carries: DRAFT until a report is signed off, then who signed it (never presented as verified)."""
        if self.is_final and self.approval is not None:
            return f"APPROVED by {self.approval.decided_by} on {self.approval.decided_at:%Y-%m-%d}. {UNVERIFIED_NOTE}"
        return DRAFT_NOTICE

    @property
    def tag(self) -> str:
        return "APPROVED" if self.is_final and self.approval is not None else "DRAFT"

    @property
    def status_line(self) -> str:
        return f"Report v{self.report.version_no} ({self.report.status}) - analysis {str(self.analysis.id)[:8]} - engine {self.analysis.engine_version}"


def load(session: Session, report: Report) -> ExportContext:
    if report.content is None:
        raise conflict("report_not_ready", "The report has no content yet")
    case = session.get(BusinessCase, report.case_id)
    analysis = an.get_analysis(session, report.analysis_id, report.case_id)
    results = an.scenario_results(session, analysis.id)
    cashflow = {r.id: list(session.execute(select(CashflowPeriod).where(CashflowPeriod.scenario_result_id == r.id)
                                           .order_by(CashflowPeriod.period_index)).scalars()) for r in results}
    snap = analysis.input_snapshot
    cost_ids = [uuid.UUID(c["id"]) for c in snap["cost_items"]]
    ben_ids = [uuid.UUID(b["id"]) for b in snap["benefit_items"]]
    by_id = lambda model, ids: {r.id: r for r in session.execute(select(model).where(model.id.in_(ids))).scalars()}  # noqa: E731
    cmap, bmap = by_id(CostItem, cost_ids), by_id(BenefitItem, ben_ids)
    costs = [cmap[i] for i in cost_ids if i in cmap]
    benefits = [bmap[i] for i in ben_ids if i in bmap]
    assumptions = list(session.execute(select(Assumption).where(Assumption.case_id == case.id, Assumption.status == "accepted")
                                       .order_by(Assumption.created_at, Assumption.id)).scalars())
    risks = list(session.execute(select(Risk).where(Risk.case_id == case.id, Risk.status == "accepted").order_by(Risk.created_at, Risk.id)).scalars())
    ref_ids = {str(ref["id"]) for row in (*costs, *benefits, *assumptions, *risks) for ref in (row.source_refs or []) if ref.get("type") == "reference" and ref.get("id")}
    refs = {}
    for rid in ref_ids:
        try:
            row = session.get(ReferenceData, uuid.UUID(rid))
        except ValueError:
            row = None
        if row is not None:
            refs[rid] = row
    return ExportContext(report, report.content, case, analysis, results, cashflow, list(an.sensitivity_rows(session, analysis.id)),
                         from_snapshot(snap), costs, benefits, assumptions, risks, refs,
                         session.execute(select(Approval).where(Approval.report_id == report.id, Approval.status == "approved")
                                         .order_by(Approval.decided_at.desc())).scalars().first())


# ------------------------------------------------------------------ shared traceability rows (one definition for md / pptx / xlsx)
def range_text(row: Any) -> str:
    lo, hi = row.uncertainty_low_rate, row.uncertainty_high_rate
    if lo is None or hi is None:
        return "not set"
    return f"{format(lo.normalize(), 'f')}x to {format(hi.normalize(), 'f')}x of the expected value"


def source_text(row: Any, references: dict[str, ReferenceData]) -> str:
    parts = []
    for ref in row.source_refs or []:
        if ref.get("type") == "reference":
            r = references.get(str(ref.get("id")))
            parts.append(f"{r.name} ({r.source_name}{', ' + r.source_date.isoformat() if r.source_date else ''}; {r.verification_status})" if r else "reference (no longer available)")
        else:
            parts.append(ref.get("label") or ref["type"].replace("_", " "))
    if not parts:
        return "none - unconfirmed estimate" if row.evidence_type == "ai_inferred" else "user entry"
    return "; ".join(parts)
