"""POC 4 integration endpoints (api-design.md section 5). POC 4 is only read; saved imports are snapshots."""
# NOTE: no `from __future__ import annotations`: FastAPI resolves the request models at import time.
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.models.schemas import Revision
from app.routers.deps import Actor, DbSession, IfMatch, Poc4, optional_revision, set_revision_header
from app.services import import_service as svc
from app.services.common import resolve_revision

router = APIRouter(tags=["poc4 integration"])
Include = Literal["process", "bottlenecks", "opportunities", "simulation"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRefIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    analysis_id: Annotated[str, Field(min_length=1, max_length=100)]


class ImportCreate(_Strict):
    source_system: Literal["poc4"] = "poc4"
    source_ref: SourceRefIn
    include: Annotated[list[Include], Field(max_length=4)] | None = None
    expected_revision: Revision | None = None


class ItemReview(_Strict):
    current_value: dict | None = None
    decision: Literal["accepted", "rejected"] | None = None


class ApplyBody(_Strict):
    expected_revision: Revision | None = None


@router.get("/integrations")
def list_integrations(poc4: Poc4):
    return {"items": [{"key": "poc4", "configured": poc4.configured, "reachable": poc4.configured and poc4.ping()}]}


@router.get("/integrations/poc4/documents")
def poc4_documents(poc4: Poc4):
    return {"items": poc4.list_documents()}


@router.get("/integrations/poc4/analyses/{analysis_id}/preview")
def poc4_preview(analysis_id: str, poc4: Poc4, include: Annotated[list[Include] | None, Query()] = None):
    return svc.preview(poc4, analysis_id, include)


@router.post("/business-cases/{case_id}/imports", status_code=201)
def create_import(case_id: uuid.UUID, body: ImportCreate, session: DbSession, actor: Actor, poc4: Poc4, response: Response, if_match: IfMatch = None):
    expected = optional_revision(body.expected_revision, if_match)
    out = svc.save_import(session, poc4, case_id, source_system=body.source_system, source_ref=body.source_ref.model_dump(), include=body.include,
                          expected_revision=expected, actor=actor)
    response.headers["Location"] = f"/api/business-cases/{case_id}/imports/{out['id']}"
    return out


@router.get("/business-cases/{case_id}/imports")
def list_imports(case_id: uuid.UUID, session: DbSession):
    return {"items": svc.list_imports(session, case_id)}


@router.get("/business-cases/{case_id}/imports/{import_id}")
def get_import(case_id: uuid.UUID, import_id: uuid.UUID, session: DbSession):
    return svc.get_import(session, case_id, import_id)


@router.patch("/business-cases/{case_id}/imports/{import_id}/items/{item_id}")
def review_item(case_id: uuid.UUID, import_id: uuid.UUID, item_id: uuid.UUID, body: ItemReview, session: DbSession, actor: Actor):
    return svc.review_item(session, case_id, import_id, item_id, current_value=body.current_value, decision=body.decision, actor=actor)


@router.post("/business-cases/{case_id}/imports/{import_id}/apply")
def apply_import(case_id: uuid.UUID, import_id: uuid.UUID, body: ApplyBody, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):
    expected = resolve_revision(body.expected_revision, if_match)
    out = svc.apply_import(session, case_id, import_id, expected_revision=expected, actor=actor)
    set_revision_header(response, out["revision"])
    return out


@router.get("/business-cases/{case_id}/imports/{import_id}/trace/{target_type}/{target_id}")
def trace(case_id: uuid.UUID, import_id: uuid.UUID, target_type: str, target_id: uuid.UUID, session: DbSession):
    return svc.trace(session, case_id, import_id, target_type, target_id)
