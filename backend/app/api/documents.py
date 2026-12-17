from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.documents import service as documents
from app.documents.tasks import enqueue_ingestion
from app.documents.uploads import MAX_UPLOAD_BYTES, InvalidUpload
from app.providers.storage import Storage, get_storage
from app.tenants import service as tenants

NOT_FOUND = "This document doesn't exist."
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}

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
    replace_older: bool
    created_at: datetime


@router.get("")
def list_documents(tenant: CanRead, session: DbSession) -> list[DocumentOut]:
    rows = documents.list_documents(session, tenant_id=tenant.tenant_id)
    return [DocumentOut.model_validate(row) for row in rows]


@router.get("/{document_id}")
def get_document(document_id: UUID, tenant: CanRead, session: DbSession) -> DocumentOut:
    row = documents.get_document(session, tenant_id=tenant.tenant_id, document_id=document_id)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return DocumentOut.model_validate(row)


@router.get(
    "/{document_id}/file",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download_document(
    document_id: UUID, tenant: CanRead, session: DbSession, storage: Files
) -> Response:
    """The file as it was uploaded. Anyone may have written it, so browsers are told to save
    it, not to run it."""
    row = documents.get_document(session, tenant_id=tenant.tenant_id, document_id=document_id)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    try:
        data = storage.read(row.storage_path)
    except FileNotFoundError as exc:
        raise HTTPException(404, "The original file is no longer stored.") from exc
    return Response(
        data,
        media_type=MEDIA_TYPES[row.doc_type],
        headers={
            "Content-Disposition": "attachment",
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/{document_id}/retry", status_code=202)
def retry_document(document_id: UUID, tenant: CanWrite, session: DbSession) -> DocumentOut:
    """Process a failed document again, without uploading it again."""
    try:
        row = documents.retry_document(
            session, enqueue_ingestion, tenant_id=tenant.tenant_id, document_id=document_id
        )
    except documents.NotFailed as exc:
        raise HTTPException(409, "This document hasn't failed.") from exc
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return DocumentOut.model_validate(row)


@router.post("", status_code=202)
def upload_document(
    file: UploadFile,
    tenant: CanWrite,
    session: DbSession,
    storage: Files,
    same_name: Annotated[documents.SameName, Form(alias="sameName")] = "reject",
) -> DocumentOut:
    """Accept a file and process it in the background. Poll the document until its status
    is "ready" or "failed". Uploading a failed file again retries it.

    If a different file with the same name exists, the answer is a 409 whose detail has the
    code "name_taken". Upload again with sameName "replace" or "keep" to decide."""
    try:
        row = documents.add_document(
            session,
            storage,
            enqueue_ingestion,
            tenant_id=tenant.tenant_id,
            user_id=tenant.user_id,
            filename=file.filename or "",
            data=file.file.read(MAX_UPLOAD_BYTES + 1),
            same_name=same_name,
        )
    except InvalidUpload as exc:
        raise HTTPException(422, str(exc)) from exc
    except documents.DuplicateDocument as exc:
        raise HTTPException(409, "This file has already been uploaded.") from exc
    except documents.NameTaken as exc:
        detail = {"code": "name_taken", "message": "A document with this name already exists."}
        raise HTTPException(409, detail) from exc
    return DocumentOut.model_validate(row)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID, tenant: CanWrite, session: DbSession, storage: Files
) -> None:
    row = documents.get_document(session, tenant_id=tenant.tenant_id, document_id=document_id)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    # Committed together with the deletion.
    tenants.record_audit(
        session,
        actor_user_id=tenant.user_id,
        tenant_id=tenant.tenant_id,
        action="document.delete",
        target_type="document",
        target_id=str(document_id),
        details={"title": row.title},
    )
    if not documents.delete_document(
        session, storage, tenant_id=tenant.tenant_id, document_id=document_id
    ):
        raise HTTPException(404, NOT_FOUND)
