"""Approval authority, review readiness and interim sign-off (approver name typed, not verified; see services/review_service.py)."""
import uuid

from fastapi import APIRouter

from pydantic import BaseModel, ConfigDict
from app.routers.deps import Actor, DbSession
from app.services import review_service as svc
from app.services.common import jsonable

router = APIRouter(tags=["approvals"])


@router.get("/approvals/authority")
def approval_authority():
    return svc.authority()


@router.get("/business-cases/{case_id}/review-status")
def review_status(case_id: uuid.UUID, session: DbSession):
    return jsonable(svc.review_status(session, case_id))


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_id: uuid.UUID
    approver_name: str
    comment: str | None = None


@router.post("/business-cases/{case_id}/approvals", status_code=201)
def approve(case_id: uuid.UUID, body: ApprovalRequest, session: DbSession, actor: Actor):
    """Interim sign-off: the approver name is typed by the caller and is NOT verified (see review_service.AUTHORITY)."""
    a, r = svc.approve_report(session, case_id, body.report_id, body.approver_name, body.comment, actor)
    return jsonable({"approval": svc.approval_out(a), "report_id": r.id, "report_status": r.status})
