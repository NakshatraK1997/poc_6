"""Upload a PDF, DOCX or TXT document to a business case and extract the use-case narrative (services/document_service.py)."""
import uuid

from fastapi import APIRouter, File, UploadFile

from app.routers.deps import Actor, DbSession, get_llm
from app.services import document_service
from fastapi import Request

router = APIRouter(tags=["documents"])


@router.post("/business-cases/{case_id}/documents", status_code=201)
def upload_document(case_id: uuid.UUID, request: Request, session: DbSession, actor: Actor, file: UploadFile = File(...)):
    data = file.file.read(document_service.MAX_BYTES + 1)
    return document_service.ingest(session, lambda: get_llm(request), case_id, file.filename or "document", data, actor)
