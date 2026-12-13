from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.documents import service as documents
from app.documents.tasks import enqueue_ingestion
from app.documents.uploads import MAX_UPLOAD_BYTES, InvalidUpload
from app.providers.storage import Storage, get_storage

router = APIRouter(prefix="/tenants/{tenant_slug}/documents", tags=["documents"])

CanRead = Annotated[TenantContext, Depends(require_tenant("documents:read"))]
CanWrite = Annotated[TenantContext, Depends(require_tenant("documents:write"))]
Files = Annotated[Storage, Depends(get_storage)]


class DocumentOut(ApiModel):
    id: UUID
    title: str
    doc_type: str
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime


@router.get("")
def list_documents(tenant: CanRead, session: DbSession) -> list[DocumentOut]:
    rows = documents.list_documents(session, tenant_id=tenant.tenant_id)
    return [DocumentOut.model_validate(row) for row in rows]


@router.get("/{document_id}")
def get_document(document_id: UUID, tenant: CanRead, session: DbSession) -> DocumentOut:
    row = documents.get_document(session, tenant_id=tenant.tenant_id, document_id=document_id)
    if row is None:
        raise HTTPException(404, "document not found")
    return DocumentOut.model_validate(row)


@router.post("", status_code=202)
def upload_document(
    file: UploadFile, tenant: CanWrite, session: DbSession, storage: Files
) -> DocumentOut:
    """Accept a file and process it in the background. Poll the document until its status
    is "ready" or "failed". Uploading a failed file again retries it."""
    try:
        row = documents.add_document(
            session,
            storage,
            enqueue_ingestion,
            tenant_id=tenant.tenant_id,
            user_id=tenant.user_id,
            filename=file.filename or "",
            data=file.file.read(MAX_UPLOAD_BYTES + 1),
        )
    except InvalidUpload as exc:
        raise HTTPException(422, str(exc)) from exc
    except documents.DuplicateDocument as exc:
        raise HTTPException(409, "This file has already been uploaded.") from exc
    return DocumentOut.model_validate(row)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID, tenant: CanWrite, session: DbSession, storage: Files
) -> None:
    if not documents.delete_document(
        session, storage, tenant_id=tenant.tenant_id, document_id=document_id
    ):
        raise HTTPException(404, "document not found")
