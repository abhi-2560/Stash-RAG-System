"""Documents of one tenant. Every function takes tenant_id and filters by it."""

import hashlib
from collections.abc import Callable, Sequence
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Document
from app.documents.uploads import check_upload
from app.providers.storage import Storage, document_dir


class DuplicateDocument(Exception):
    pass


def list_documents(session: Session, *, tenant_id: UUID) -> Sequence[Document]:
    return session.scalars(
        select(Document)
        .where(Document.tenant_id == tenant_id)
        .order_by(Document.created_at.desc(), Document.id)
    ).all()


def get_document(session: Session, *, tenant_id: UUID, document_id: UUID) -> Document | None:
    return session.scalar(
        select(Document).where(Document.tenant_id == tenant_id, Document.id == document_id)
    )


def add_document(
    session: Session,
    storage: Storage,
    enqueue: Callable[..., None],
    *,
    tenant_id: UUID,
    user_id: UUID,
    filename: str,
    data: bytes,
) -> Document:
    """Store the file and queue it for ingestion. Uploading a file that failed or is still
    waiting queues it again; any other duplicate raises DuplicateDocument."""
    title, doc_type = check_upload(filename, data)
    content_hash = hashlib.sha256(data).hexdigest()

    existing = session.scalar(
        select(Document)
        .where(Document.tenant_id == tenant_id, Document.content_hash == content_hash)
        .with_for_update()
    )
    if existing is not None:
        if existing.status not in ("failed", "pending"):
            raise DuplicateDocument
        existing.status, existing.error = "pending", None
        enqueue(session, tenant_id=tenant_id, document_id=existing.id)
        session.commit()
        return existing

    document_id = uuid4()
    folder = document_dir(tenant_id, document_id)
    document = Document(
        id=document_id,
        tenant_id=tenant_id,
        uploaded_by=user_id,
        title=title,
        doc_type=doc_type,
        storage_path=f"{folder}/original.{doc_type}",
        content_hash=content_hash,
    )
    try:
        storage.write(document.storage_path, data)
        session.add(document)
        session.flush()
        enqueue(session, tenant_id=tenant_id, document_id=document_id)
        session.commit()
    except Exception as exc:
        session.rollback()
        storage.delete_dir(folder)
        if isinstance(exc, IntegrityError):  # the same file was uploaded at the same moment
            raise DuplicateDocument from exc
        raise
    return document


def delete_document(
    session: Session, storage: Storage, *, tenant_id: UUID, document_id: UUID
) -> bool:
    """Chunks go with the row. A job still running for it notices and cleans up."""
    deleted = session.scalar(
        delete(Document)
        .where(Document.tenant_id == tenant_id, Document.id == document_id)
        .returning(Document.id)
    )
    session.commit()
    if deleted is None:
        return False
    storage.delete_dir(document_dir(tenant_id, document_id))
    return True
