"""Report endpoints (api-design.md section 10). Generation is asynchronous: 202 + polling GET /api/reports/{id}."""
# NOTE: no `from __future__ import annotations`: FastAPI resolves the request models at import time.
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.models.schemas import Revision
from app.routers.deps import Actor, DbSession, IfMatch, get_llm, optional_revision
from app.services import report_service as svc

router = APIRouter(tags=["reports"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportCreate(_Strict):
    formats: Annotated[list[Literal["json", "md", "pptx", "xlsx", "docx"]], Field(min_length=1, max_length=5)] | None = None
    include_narrative: bool = True
    expected_revision: Revision | None = None


def _accepted(report_id, status: str = "queued") -> JSONResponse:
    url = f"/api/reports/{report_id}"
    return JSONResponse({"id": str(report_id), "status": status, "status_url": url}, status_code=202, headers={"Location": url, "Retry-After": "3"})


@router.post("/business-cases/{case_id}/reports", status_code=202)
def create_report(case_id: uuid.UUID, body: ReportCreate, request: Request, session: DbSession, actor: Actor, background: BackgroundTasks,
                  if_match: IfMatch = None):
    expected = optional_revision(body.expected_revision, if_match)
    llm = get_llm(request) if body.include_narrative else None  # 503 llm_not_configured before anything is created
    report = svc.request_report(session, case_id, formats=body.formats, include_narrative=body.include_narrative, expected_revision=expected, actor=actor)
    if not body.include_narrative:
        # Stored results only: no model call, so it completes before the response (api-design.md section 10).
        svc.generate(request.app.state.session_factory, None, request.app.state.settings, report.id)
        session.expire_all()
        out = svc.report_out(session, svc.get_report(session, report.id))
        return JSONResponse(out, status_code=201, headers={"Location": out["status_url"]})
    background.add_task(svc.generate, request.app.state.session_factory, llm, request.app.state.settings, report.id)
    return _accepted(report.id)


@router.get("/business-cases/{case_id}/reports")
def list_reports(case_id: uuid.UUID, session: DbSession):
    return {"items": svc.list_reports(session, case_id)}


@router.get("/reports/{report_id}")
def get_report(report_id: uuid.UUID, session: DbSession, response: Response):
    r = svc.get_report(session, report_id)
    if r.status in svc.ACTIVE:
        response.headers["Retry-After"] = "3"
    return svc.report_out(session, r)


@router.get("/reports/{report_id}/download")
def download_report(report_id: uuid.UUID, session: DbSession, format: Annotated[Literal["json", "md", "pptx", "xlsx", "docx"], Query()] = "md"):
    body, media, filename = svc.download(session, report_id, format)
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/reports/{report_id}/finalize")
def finalize_report(report_id: uuid.UUID, session: DbSession, actor: Actor):
    return svc.report_out(session, svc.finalize_report(session, report_id, actor=actor))


@router.post("/reports/{report_id}/retry", status_code=202)
def retry_report(report_id: uuid.UUID, request: Request, session: DbSession, actor: Actor, background: BackgroundTasks):
    existing = svc.get_report(session, report_id)
    narrative = svc._requested_options(session, existing)["include_narrative"]
    llm = get_llm(request) if narrative else None
    report = svc.retry_report(session, report_id, actor=actor)
    background.add_task(svc.generate, request.app.state.session_factory, llm, request.app.state.settings, report.id)
    return _accepted(report.id)
