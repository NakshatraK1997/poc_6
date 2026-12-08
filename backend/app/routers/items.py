"""Routes for inputs, cost-items, benefit-items and assumptions (api-design.md section 3). One factory, four collections."""
# NOTE: no `from __future__ import annotations` here: the handlers use request models built at import time.
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from app.models import enums as E
from app.models import schemas
from app.routers.deps import Actor, DbSession, ExpectedRevisionQuery, IfMatch, set_revision_header
from app.services import item_service
from app.services.common import resolve_revision
from app.services.item_service import KINDS, Kind

StatusFilter = Literal[E.STATUSES]  # type: ignore[valid-type]
SourceFilter = Literal[E.SOURCE_TYPES]  # type: ignore[valid-type]


def build_router(kind: Kind) -> APIRouter:
    body = kind.body
    name = "".join(p.title() for p in kind.path.split("-"))
    Create = schemas._create_model(body, f"{name}Create")
    Patch = schemas._patch_model(body, f"{name}Patch")
    BulkItem, Bulk = schemas._bulk_models(body, name)
    router = APIRouter(prefix=f"/business-cases/{{case_id}}/{kind.path}", tags=[kind.path])
    out = kind.out

    @router.get("")
    def list_items(case_id: uuid.UUID, session: DbSession, status: StatusFilter | None = None, source_type: SourceFilter | None = None,
                   limit: Annotated[int, Query(ge=1, le=200)] = 50, cursor: str | None = None):
        items, next_cursor = item_service.list_items(session, kind, case_id, status, source_type, limit, cursor)
        return {"items": items, "next_cursor": next_cursor}

    @router.post("", status_code=201, response_model=out)
    def create_item(case_id: uuid.UUID, payload: Create, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):  # type: ignore[valid-type]
        expected = resolve_revision(payload.expected_revision, if_match)
        data = payload.model_dump(exclude={"expected_revision"}, exclude_unset=True)
        item = item_service.create_item(session, kind, case_id, data, expected_revision=expected, actor=actor)
        set_revision_header(response, item.revision)
        response.headers["Location"] = f"/api/business-cases/{case_id}/{kind.path}/{item.id}"
        return item

    @router.put("")
    def bulk_put(case_id: uuid.UUID, payload: Bulk, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):  # type: ignore[valid-type]
        expected = resolve_revision(payload.expected_revision, if_match)
        items = [i.model_dump(exclude_unset=True) for i in payload.items]
        result, revision = item_service.bulk_put(session, kind, case_id, items, expected_revision=expected, actor=actor)
        set_revision_header(response, revision)
        return {"items": result, "revision": revision}

    @router.post("/review")
    def review(case_id: uuid.UUID, payload: schemas.ReviewBody, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):
        expected = resolve_revision(payload.expected_revision, if_match)
        decisions = [d.model_dump() for d in payload.decisions]
        result, revision = item_service.review(session, kind, case_id, decisions, expected_revision=expected, actor=actor)
        set_revision_header(response, revision)
        return {"items": result, "revision": revision}

    @router.get("/{item_id}", response_model=out)
    def get_item(case_id: uuid.UUID, item_id: uuid.UUID, session: DbSession):
        return item_service.get_item(session, kind, case_id, item_id)

    @router.patch("/{item_id}", response_model=out)
    def patch_item(case_id: uuid.UUID, item_id: uuid.UUID, payload: Patch, session: DbSession, actor: Actor, response: Response,  # type: ignore[valid-type]
                   if_match: IfMatch = None):
        expected = resolve_revision(payload.expected_revision, if_match)
        data = payload.model_dump(exclude_unset=True, exclude={"expected_revision"})
        item = item_service.patch_item(session, kind, case_id, item_id, data, expected_revision=expected, actor=actor)
        set_revision_header(response, item.revision)
        return item

    @router.delete("/{item_id}", status_code=204)
    def delete_item(case_id: uuid.UUID, item_id: uuid.UUID, session: DbSession, actor: Actor, expected_revision: ExpectedRevisionQuery = None,
                    if_match: IfMatch = None):
        expected = resolve_revision(None, if_match, expected_revision)
        revision = item_service.delete_item(session, kind, case_id, item_id, expected_revision=expected, actor=actor)
        return Response(status_code=204, headers={"X-Case-Revision": str(revision)})

    return router


routers = [build_router(k) for k in KINDS.values()]
