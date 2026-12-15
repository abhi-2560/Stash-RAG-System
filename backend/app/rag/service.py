"""Answer a question from a tenant's documents."""

import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy import delete, select, tuple_
from sqlalchemy.orm import Session

from app.db.models import Query
from app.documents.indexes import get_active_index
from app.providers.llm import LLMClient
from app.providers.vector_store import Hit, PgVectorStore
from app.rag.prompt import (
    CITE_REMINDER,
    SCHEMA,
    SYSTEM,
    build_prompt,
    extract_citations,
)

TOP_K = 8
NO_ANSWER = "I couldn't find an answer to that in your documents."


@dataclass(frozen=True)
class Citation:
    marker: str  # as it appears in the answer, e.g. "S1"
    document_id: str
    doc_title: str
    page: int | None
    snippet: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class Answer:
    text: str
    answered: bool
    citations: list[Citation]
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0  # time the model took


@dataclass(frozen=True)
class SearchIndex:
    version_id: int
    embed_model: str


def get_search_index(session: Session, tenant_id: UUID) -> SearchIndex | None:
    """The index the app searches. None until the tenant's first document is processed."""
    index = get_active_index(session, tenant_id)
    return SearchIndex(index.id, index.embed_model) if index else None


# retrieve and generate_answer are what the eval harness measures. They store nothing.


def retrieve(
    session: Session,
    llm: LLMClient,
    *,
    tenant_id: UUID,
    question: str,
    index: SearchIndex,
    top_k: int = TOP_K,
) -> list[Hit]:
    """The closest chunks, best first. Ends the transaction before the model call, so a slow
    one doesn't tie up a database connection."""
    session.commit()
    vector = llm.embed_query(index.embed_model, question)
    hits = PgVectorStore(session).search(
        tenant_id=tenant_id, index_version_id=index.version_id, embedding=vector, limit=top_k
    )
    session.commit()
    return hits


def generate_answer(llm: LLMClient, *, question: str, hits: list[Hit], model: str) -> Answer:
    if not hits:
        return Answer(NO_ANSWER, False, [])
    prompt = build_prompt(question, hits)
    tokens_in = tokens_out = 0
    seconds = 0.0
    # The model forgets its citations in 2 to 3% of answers, mostly correct ones, so it gets
    # a second chance. An answer that still cites nothing can't be checked and is refused.
    for attempt in (prompt, prompt + CITE_REMINDER):
        generation = llm.generate_json(model, system=SYSTEM, prompt=attempt, schema=SCHEMA)
        tokens_in += generation.tokens_in
        tokens_out += generation.tokens_out
        seconds += generation.seconds
        answerable = generation.data.get("answerable") is True
        text, cited = extract_citations(str(generation.data.get("answer", "")), len(hits))
        if cited or not (answerable and text):
            break
    answered = answerable and bool(cited)
    return Answer(
        text=text if answered else NO_ANSWER,
        answered=answered,
        citations=[_citation(n, hits[n - 1]) for n in cited] if answered else [],
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        seconds=seconds,
    )


def ask(
    session: Session, llm: LLMClient, *, tenant_id: UUID, user_id: UUID, question: str, model: str
) -> tuple[Query, Answer]:
    """Answer a user's question and save it. Caller commits."""
    started = time.perf_counter()
    index = get_search_index(session, tenant_id)
    hits = (
        retrieve(session, llm, tenant_id=tenant_id, question=question, index=index) if index else []
    )
    answer = generate_answer(llm, question=question, hits=hits, model=model)
    query = Query(
        tenant_id=tenant_id,
        user_id=user_id,
        index_version_id=index.version_id if index else None,
        question=question,
        answer=answer.text,
        # Empty means the question was not answered.
        citations=[asdict(citation) for citation in answer.citations],
        model=model,
        latency_ms=round((time.perf_counter() - started) * 1000),
        tokens_in=answer.tokens_in,
        tokens_out=answer.tokens_out,
    )
    session.add(query)
    session.flush()
    return query, answer


def list_queries(
    session: Session, *, tenant_id: UUID, user_id: UUID, limit: int, before: UUID | None = None
) -> Sequence[Query]:
    """One person's own questions, newest first. `before` is the ID of the oldest one seen."""
    statement = (
        select(Query)
        .where(Query.tenant_id == tenant_id, Query.user_id == user_id)
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(limit)
    )
    if before is not None:
        seen = select(Query.created_at, Query.id).where(
            Query.id == before, Query.tenant_id == tenant_id, Query.user_id == user_id
        )
        statement = statement.where(tuple_(Query.created_at, Query.id) < seen.scalar_subquery())
    return session.scalars(statement).all()


def delete_tenant_queries(session: Session, tenant_id: UUID) -> None:
    """Caller commits."""
    session.execute(delete(Query).where(Query.tenant_id == tenant_id))


def _citation(number: int, hit: Hit) -> Citation:
    return Citation(
        marker=f"S{number}",
        document_id=str(hit.document_id),
        doc_title=hit.doc_title,
        page=hit.page,
        snippet=hit.content,
        char_start=hit.char_start,
        char_end=hit.char_end,
    )
