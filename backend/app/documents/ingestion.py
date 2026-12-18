"""Parse, chunk, embed, and index one document. Runs in the worker."""

import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Document
from app.documents.chunking import chunk_pages
from app.documents.indexes import ensure_active_index
from app.documents.parsing import ParsedDocument, parse
from app.documents.service import delete_replaced, get_document
from app.providers.llm import LLMClient
from app.providers.storage import Storage, document_dir
from app.providers.vector_store import NewChunk, PgVectorStore
from app.usage import service as usage
from app.usage.metering import MeteredLLM

logger = logging.getLogger(__name__)


def ingest(
    session: Session, storage: Storage, llm: LLMClient, *, tenant_id: UUID, document_id: UUID
) -> None:
    """Safe to run again: the document's old chunks are replaced in one transaction.

    No transaction stays open during parsing and embedding, which can take minutes.
    """
    document = get_document(session, tenant_id=tenant_id, document_id=document_id)
    if document is None:
        return  # deleted while the job was waiting
    document.status, document.error = "processing", None
    document.attempts += 1
    document.processing_started_at = func.now()
    index = ensure_active_index(session, tenant_id)
    index_id, embed_model = index.id, index.embed_model
    chunk_size, overlap = index.chunk_size, index.overlap
    title, doc_type, storage_path = document.title, document.doc_type, document.storage_path
    session.commit()

    llm = MeteredLLM(llm)

    def spent() -> None:
        usage.record(session, llm, tenant_id=tenant_id, kind="document")

    parsed_path = f"{document_dir(tenant_id, document_id)}/parsed.json"
    parsed = load_parsed(storage, parsed_path)
    if parsed is None:
        parsed = parse(storage.read(storage_path), doc_type)
        storage.write(parsed_path, parsed.to_json())

    try:
        chunks = chunk_and_embed(
            llm,
            parsed,
            title=title,
            chunk_size=chunk_size,
            overlap=overlap,
            embed_model=embed_model,
        )
    except Exception:
        spent()  # for the requests that did go through
        session.commit()
        raise

    # Locked, so the document can't be deleted between this check and the commit.
    document = session.scalar(
        select(Document)
        .where(Document.tenant_id == tenant_id, Document.id == document_id)
        .with_for_update()
    )
    spent()
    if document is None:
        session.commit()
        storage.delete_dir(document_dir(tenant_id, document_id))
        return
    PgVectorStore(session).replace_document(
        tenant_id=tenant_id,
        index_version_id=index_id,
        document_id=document_id,
        doc_title=title,
        doc_type=doc_type,
        chunks=chunks,
    )
    document.parsed_path = parsed_path
    document.status = "ready"
    document.chunk_count = len(chunks)
    document.page_count = len(parsed.page_starts) or None
    document.processed_at = func.now()
    # In the same transaction, so a question finds either the old version or the new one.
    replaced = delete_replaced(session, document)
    session.commit()
    for old_id in replaced:
        storage.delete_dir(document_dir(tenant_id, old_id))
    logger.info("document %s: %d chunks", document_id, len(chunks))


def load_parsed(storage: Storage, path: str) -> ParsedDocument | None:
    """Text extracted by an earlier attempt. Reading a large PDF takes minutes, and a
    document's file never changes."""
    try:
        return ParsedDocument.from_json(storage.read(path))
    except FileNotFoundError:
        return None


def chunk_and_embed(
    llm: LLMClient,
    parsed: ParsedDocument,
    *,
    title: str,
    chunk_size: int,
    overlap: int,
    embed_model: str,
) -> list[NewChunk]:
    spans = chunk_pages(parsed.text, parsed.page_starts, chunk_size=chunk_size, overlap=overlap)
    contents = [parsed.text[span.start : span.end] for span in spans]
    vectors = llm.embed_documents(embed_model, contents, title=title)
    return [
        NewChunk(content, span.start, span.end, parsed.page_at(span.start), vector)
        for content, span, vector in zip(contents, spans, vectors, strict=True)
    ]


def mark_failed(session: Session, *, tenant_id: UUID, document_id: UUID, error: str) -> None:
    session.rollback()
    document = get_document(session, tenant_id=tenant_id, document_id=document_id)
    if document is not None:
        document.status, document.error = "failed", error
        document.processed_at = func.now()
        session.commit()
