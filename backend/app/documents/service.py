"""Documents of one tenant. Every function takes tenant_id and filters by it."""

import hashlib
from collections.abc import Callable, Sequence
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Document
from app.documents.uploads import check_upload
from app.providers.storage import Storage, document_dir, tenant_dir

# What to do when another document already has the new one's name and type.
SameName = Literal["reject", "replace", "keep"]


class DuplicateDocument(Exception):
    """The very same file is already there."""


class NameTaken(Exception):
    """A different file with this name is already there."""


class NotFailed(Exception):
    """Only failed documents can be retried."""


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
    same_name: SameName = "reject",
) -> Document:
    """Store the file and queue it for ingestion. Uploading a file that failed or is still
    waiting queues it again; any other duplicate raises DuplicateDocument.

    With "replace", older documents with the same name stay in use until this one is ready.
    """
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
        _queue_again(session, enqueue, existing)
        return existing

    namesakes = session.scalars(
        select(Document.status).where(
            Document.tenant_id == tenant_id, Document.title == title, Document.doc_type == doc_type
        )
    ).all()
    only_failed = bool(namesakes) and all(status == "failed" for status in namesakes)
    if namesakes and not only_failed and same_name == "reject":
        raise NameTaken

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
        # A corrected version of a file that failed needs no question.
        replace_older=same_name == "replace" or (only_failed and same_name != "keep"),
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


def retry_document(
    session: Session, enqueue: Callable[..., None], *, tenant_id: UUID, document_id: UUID
) -> Document | None:
    """Process a failed document again, from the file that is already stored."""
    document = session.scalar(
        select(Document)
        .where(Document.tenant_id == tenant_id, Document.id == document_id)
        .with_for_update()
    )
    if document is None:
        return None
    if document.status != "failed":
        raise NotFailed
    _queue_again(session, enqueue, document)
    return document


def _queue_again(session: Session, enqueue: Callable[..., None], document: Document) -> None:
    document.status, document.error = "pending", None
    enqueue(session, tenant_id=document.tenant_id, document_id=document.id)
    session.commit()


def delete_replaced(session: Session, document: Document) -> list[UUID]:
    """Delete the documents this one replaces. The caller commits, then deletes the files of
    the returned IDs."""
    if not document.replace_older:
        return []
    return list(
        session.scalars(
            delete(Document)
            .where(
                Document.tenant_id == document.tenant_id,
                Document.title == document.title,
                Document.doc_type == document.doc_type,
                Document.created_at < document.created_at,
            )
            .returning(Document.id)
        )
    )


def delete_tenant_documents(session: Session, tenant_id: UUID) -> None:
    """Chunks go with the rows. The caller commits, then calls delete_tenant_files."""
    session.execute(delete(Document).where(Document.tenant_id == tenant_id))


def delete_tenant_files(storage: Storage, tenant_id: UUID) -> None:
    storage.delete_dir(tenant_dir(tenant_id))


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
