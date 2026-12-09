"""Review checklist, the approval-authority statement and interim sign-off.

There is a shared API key and no individual login (app/security.py), so an approver cannot be *verified*. The product owner chose the
interim model (OQ-1): a person signs off a report by typing their name. The name and the sign-off are recorded in `approvals`, but they are
always labelled "not verified" in the API and in every export. See docs/approval-and-authorisation.md for what verified approval needs.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError, conflict
from app.models.orm import Approval, Assumption, BenefitItem, CostItem, Report, Risk, Scenario
from app.security import ACTOR_VERIFIED
from app.services import analysis_service as an
from app.services.common import get_case

AUTHORITY: dict[str, Any] = {
    "authentication": "shared_api_key",
    "individual_identity_verified": ACTOR_VERIFIED,
    "approval_enabled": True,
    "reason": "Interim model: the API is protected by one shared key, so anyone who can use it can sign off a report by typing an approver name. "
              "The name is not verified and is shown as such on every approved report and export.",
    "required_to_enable": [  # what *verified* approval would need; not required for the interim sign-off
        "Individual authentication (for example Supabase Auth or the company SSO) so every request carries a verified user id",
        "A role model: consultant, client finance reviewer and sign-off approver, with a separation-of-duties rule",
        "An approvals API that checks the verified role server-side and writes the existing approvals table",
        "Product-owner decision on OQ-1 (approve the interim model or require login)",
    ],
}


def authority() -> dict[str, Any]:
    return AUTHORITY


UNVERIFIED_NOTE = "Approver name entered by the user; not verified by login."


def approval_out(a: Approval | None) -> dict[str, Any] | None:
    if a is None:
        return None
    return {"id": a.id, "report_id": a.report_id, "status": a.status, "approver_name": a.decided_by, "comment": a.comment, "decided_at": a.decided_at,
            "case_revision": a.case_revision, "identity_verified": False, "note": UNVERIFIED_NOTE}


def approval_for_report(session: Session, report_id: uuid.UUID) -> Approval | None:
    return session.execute(select(Approval).where(Approval.report_id == report_id, Approval.status == "approved")
                           .order_by(Approval.decided_at.desc())).scalars().first()


def approve_report(session: Session, case_id: uuid.UUID, report_id: uuid.UUID, approver_name: str, comment: str | None, actor: str | None) -> tuple[Approval, Report]:
    """Sign off a draft report: records the approval and makes the report final (no DRAFT label). The case itself stays editable."""
    from app.services.common import lock_case, record_event

    name = (approver_name or "").strip()
    if not name:
        raise ApiError(422, "field.required", "approver_name is required", field="approver_name")
    if len(name) > 120 or (comment and len(comment) > 2000):
        raise ApiError(422, "field.too_long", "approver_name must be at most 120 characters and the comment at most 2000", field="approver_name")
    case = lock_case(session, case_id)
    r = session.get(Report, report_id)
    if r is None or r.case_id != case.id:
        from app.errors import not_found
        raise not_found("Report")
    session.refresh(r)
    if r.status != "draft":
        raise conflict("report_not_draft", f"Only a draft report can be approved (status is {r.status})")
    status = review_status(session, case_id)
    if status["pending"] and any(status["pending"].values()):
        raise conflict("proposals_pending", "Decide the pending AI proposals (accept or reject) before approving")
    if r.case_revision != case.revision:
        raise conflict("stale_report", "The case changed after this report was generated; generate a new report")
    current = an.current_analysis(session, case.id)
    if current is None or current.id != r.analysis_id or an.is_stale(session, current):
        raise conflict("stale_analysis", "The report is not based on the current analysis; generate a new report")
    now = datetime.now(timezone.utc)
    a = Approval(case_id=case.id, case_revision=case.revision, analysis_id=r.analysis_id, report_id=r.id, status="approved", requested_by=actor,
                 decided_by=name, comment=(comment or "").strip() or None, requested_at=now, decided_at=now)
    session.add(a)
    r.status = "final"
    record_event(session, case, "report.approved", actor, "report", r.id,
                 after={"version_no": r.version_no, "content_hash": r.content_hash, "approver_name": name, "identity_verified": False})
    session.commit()
    session.refresh(a)
    session.refresh(r)
    return a, r


def _count(session: Session, model, case_id: uuid.UUID, status: str) -> int:
    return session.execute(select(func.count()).select_from(model).where(model.case_id == case_id, model.status == status)).scalar_one()


def review_status(session: Session, case_id: uuid.UUID) -> dict[str, Any]:
    case = get_case(session, case_id)
    pending = {name: _count(session, model, case_id, "proposed") for name, model in
               (("cost_items", CostItem), ("benefit_items", BenefitItem), ("assumptions", Assumption), ("risks", Risk), ("scenarios", Scenario))}
    accepted = {name: _count(session, model, case_id, "accepted") for name, model in (("cost_items", CostItem), ("benefit_items", BenefitItem))}
    analysis = an.current_analysis(session, case_id)
    stale = analysis is not None and an.is_stale(session, analysis)
    report = session.execute(select(Report).where(Report.case_id == case_id, Report.status.in_(("draft", "final"))).order_by(Report.version_no.desc())).scalars().first()
    final = session.execute(select(Report).where(Report.case_id == case_id, Report.status == "final").order_by(Report.version_no.desc())).scalars().first()
    signed = approval_for_report(session, final.id) if final else None
    items_pending = pending["cost_items"] + pending["benefit_items"] + pending["assumptions"]
    risk_pending = pending["risks"] + pending["scenarios"]

    def stage(key: str, label: str, who: str, state: str, detail: str) -> dict[str, str]:
        return {"key": key, "label": label, "owner_role": who, "state": state, "detail": detail}

    stages = [
        stage("scope_review", "Scope confirmed", "Consultant", "done" if case.scope_summary else "pending",
              "Scope summary is recorded on the case." if case.scope_summary else "Confirm the Scoper output (or enter the scope) on the pipeline page."),
        stage("item_review", "Cost, benefit and assumption proposals reviewed", "Consultant", "pending" if items_pending else ("done" if sum(accepted.values()) else "pending"),
              f"{items_pending} proposal(s) waiting for a decision." if items_pending else (f"{accepted['cost_items']} cost and {accepted['benefit_items']} benefit item(s) accepted."
                                                                                          if sum(accepted.values()) else "No items accepted yet.")),
        stage("baseline_validation", "Baseline figures validated by client finance", "Client finance", "info",
              "Not recorded in this tool. Validate the figures with the client before approving."),
        stage("analysis_current", "Financial analysis is current", "System", "done" if analysis is not None and not stale else "pending",
              "The stored analysis matches the case revision." if analysis is not None and not stale else "Run the financial analysis (the case changed or none exists)."),
        stage("scenario_risk_review", "Scenarios and risks reviewed", "Consultant", "pending" if risk_pending else "done",
              f"{risk_pending} risk/scenario proposal(s) waiting for a decision." if risk_pending else "No risk or scenario proposals are waiting."),
        stage("report_draft", "Report generated", "Consultant", "done" if report else "pending",
              f"Report v{report.version_no} is {report.status}." if report else "Generate the report after the analysis is current."),
        stage("final_signoff", "Final sign-off before client delivery", "Approver", "done" if signed else "pending",
              (f"Report v{final.version_no} signed off by {signed.decided_by} ({UNVERIFIED_NOTE.lower()})" if signed else
               "Approve a draft report to sign it off. The approver name is typed, not verified.")),
    ]
    return {"case_id": case.id, "case_status": case.status, "revision": case.revision, "authority": AUTHORITY, "pending": pending, "stages": stages,
            "can_generate_report": analysis is not None and not stale and analysis.analysis_scope == "combined",  # undecided proposals do not block a draft: the report uses accepted items only
            "can_deliver_to_client": signed is not None, "approval": approval_out(signed),
            "delivery_notice": (f"Report v{final.version_no} is approved by {signed.decided_by}. {UNVERIFIED_NOTE}" if signed else
                                "Exports are drafts for internal review until a report is approved.")}
