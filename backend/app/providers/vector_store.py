"""Chunk storage, and search by meaning (vectors) and by words (Postgres full-text search).
See docs/hybrid-search.md."""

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

# The most distinct words of a question that keyword search uses, so a long pasted text
# can't make a huge query.
MAX_QUERY_TERMS = 64

# A chunk matches if it has any of the question's words: requiring all of them, as
# websearch_to_tsquery does, finds nothing for most questions written as sentences. The
# query is built from the question's lexemes as they are, quoted for the tsquery syntax, and
# cast without processing them again. A question with no words left (only "what is the")
# gives NULL, and no rows. Ranked by ts_rank with length normalization (1): ts_rank_cd found
# the evidence for 0.73 of the eval questions on its own, this for 0.88, and only this kept
# hybrid search close to vector search (docs/hybrid-search.md, section 14).
_KEYWORD_SEARCH = """
WITH terms AS (
  SELECT lexeme
  FROM unnest(tsvector_to_array(to_tsvector('english', :question))) AS lexeme
  LIMIT :max_terms
),
query AS (
  SELECT string_agg(
           '''' || replace(replace(lexeme, '\\', '\\\\'), '''', '''''') || '''',
           ' | '
         )::tsquery AS q
  FROM terms
)
SELECT c.id, c.document_id, c.doc_title, c.content, c.char_start, c.char_end, c.page,
       ts_rank(c.content_tsv, query.q, 1) AS rank
FROM chunks c, query
WHERE query.q IS NOT NULL
  AND c.tenant_id = :tenant_id
  AND c.index_version_id = {version}
  AND c.content_tsv @@ query.q
ORDER BY rank DESC, c.id
LIMIT :limit
"""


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
    # Higher is better: cosine similarity from search, word rank from keyword_search, and
    # the merged score in hybrid search. Only compare scores from the same search.
    score: float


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

    def keyword_search(
        self, *, tenant_id: UUID, index_version_id: int, question: str, limit: int
    ) -> list[Hit]: ...


class PgVectorStore:
    """Works inside the caller's transaction, so a document and its chunks change together.
    Deleting a document deletes its chunks through the foreign key."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_index(self, index_version_id: int) -> None:
        # A function from migration 0006: the app's role can't create indexes itself.
        self._session.execute(
            text("SELECT create_chunk_index(:version)"), {"version": int(index_version_id)}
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

    def keyword_search(
        self, *, tenant_id: UUID, index_version_id: int, question: str, limit: int
    ) -> list[Hit]:
        """Chunks with any of the question's words, the best matches first."""
        # The version is a literal for the same reason as in search().
        statement = text(_KEYWORD_SEARCH.format(version=int(index_version_id)))
        rows = self._session.execute(
            statement,
            {
                "question": question,
                "tenant_id": tenant_id,
                "limit": limit,
                "max_terms": MAX_QUERY_TERMS,
            },
        )
        return [Hit(*row) for row in rows]
