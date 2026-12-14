"""Chunk storage and vector search."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import delete, insert, literal_column, select, text
from sqlalchemy.orm import Session

from app.db.models import Chunk

# How many candidates the approximate index considers. With pgvector's default of 40, it
# missed the best passage for 10 of 72 questions on a 500-page test document; with 200, for
# none. The difference is a few milliseconds.
EF_SEARCH = 200


@dataclass(frozen=True)
class NewChunk:
    content: str
    char_start: int
    char_end: int
    page: int | None
    embedding: Sequence[float]


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    document_id: UUID
    doc_title: str
    content: str
    char_start: int
    char_end: int
    page: int | None
    score: float  # cosine similarity; higher is closer


class VectorStore(Protocol):
    def create_index(self, index_version_id: int) -> None: ...

    def drop_index(self, index_version_id: int) -> None: ...

    def replace_document(
        self,
        *,
        tenant_id: UUID,
        index_version_id: int,
        document_id: UUID,
        doc_title: str,
        doc_type: str,
        chunks: Sequence[NewChunk],
    ) -> None: ...

    def search(
        self, *, tenant_id: UUID, index_version_id: int, embedding: Sequence[float], limit: int
    ) -> list[Hit]: ...


class PgVectorStore:
    """Works inside the caller's transaction, so a document and its chunks change together.
    Deleting a document deletes its chunks through the foreign key."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_index(self, index_version_id: int) -> None:
        version = int(index_version_id)  # DDL can't take bound parameters
        self._session.execute(
            text(
                f"CREATE INDEX chunks_hnsw_v{version} ON chunks "
                f"USING hnsw (embedding vector_cosine_ops) WHERE index_version_id = {version}"
            )
        )

    def drop_index(self, index_version_id: int) -> None:
        self._session.execute(text(f"DROP INDEX IF EXISTS chunks_hnsw_v{int(index_version_id)}"))

    def replace_document(
        self,
        *,
        tenant_id: UUID,
        index_version_id: int,
        document_id: UUID,
        doc_title: str,
        doc_type: str,
        chunks: Sequence[NewChunk],
    ) -> None:
        self._session.execute(
            delete(Chunk).where(
                Chunk.tenant_id == tenant_id,
                Chunk.index_version_id == index_version_id,
                Chunk.document_id == document_id,
            )
        )
        rows: list[dict[str, Any]] = [
            {
                "tenant_id": tenant_id,
                "index_version_id": index_version_id,
                "document_id": document_id,
                "doc_title": doc_title,
                "doc_type": doc_type,
                "content": chunk.content,
                "char_start": chunk.char_start,
                "char_end": chunk.char_end,
                "page": chunk.page,
                "embedding": chunk.embedding,
            }
            for chunk in chunks
        ]
        if rows:
            self._session.execute(insert(Chunk), rows)

    def search(
        self, *, tenant_id: UUID, index_version_id: int, embedding: Sequence[float], limit: int
    ) -> list[Hit]:
        distance = Chunk.embedding.cosine_distance(embedding)
        # The version must be a literal in the SQL. As a bound parameter, Postgres can't
        # match it to the partial index once it reuses a generic plan, and scans the table.
        version = literal_column(str(int(index_version_id)))
        self._session.execute(text(f"SET LOCAL hnsw.ef_search = {EF_SEARCH}"))
        rows = self._session.execute(
            select(
                Chunk.id,
                Chunk.document_id,
                Chunk.doc_title,
                Chunk.content,
                Chunk.char_start,
                Chunk.char_end,
                Chunk.page,
                1 - distance,
            )
            .where(Chunk.tenant_id == tenant_id, Chunk.index_version_id == version)
            .order_by(distance)
            .limit(limit)
        )
        return [Hit(*row) for row in rows]
