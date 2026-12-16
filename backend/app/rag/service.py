"""Answer a question from a tenant's documents."""

import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.db.models import Query, User
from app.documents.indexes import get_active_index
from app.providers.llm import LLMClient, LLMError
from app.providers.vector_store import Hit, PgVectorStore
from app.rag import conversations, followup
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
    session: Session,
    llm: LLMClient,
    *,
    tenant_id: UUID,
    user_id: UUID,
    question: str,
    model: str,
    conversation_id: UUID | None = None,
) -> tuple[Query, Answer]:
    """Answer a user's question in one of their conversations, or a new one, and save it.
    Caller commits, except when the model fails: then the question is saved as failed here,
    and the error is raised."""
    started = time.perf_counter()
    conversation_id = conversations.get_or_create(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        question=question,
    )
    turns = conversations.recent_turns(
        session, tenant_id=tenant_id, conversation_id=conversation_id
    )
    index = get_search_index(session, tenant_id)
    # Also keeps the conversation if the model fails below, and frees the connection.
    session.commit()

    rewrite = followup.Rewrite(None)
    try:
        hits: list[Hit] = []
        if index:
            rewrite = followup.rewrite(llm, turns=turns, message=question, model=model)
            standalone = rewrite.question or question
            hits = retrieve(session, llm, tenant_id=tenant_id, question=standalone, index=index)
        answer = generate_answer(llm, question=rewrite.question or question, hits=hits, model=model)
    except LLMError as exc:
        session.rollback()
        session.add(
            Query(
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conversation_id,
                index_version_id=index.version_id if index else None,
                question=question,
                search_query=rewrite.question,
                outcome="error",
                # For whoever debugs it. May quote the provider, so it is never shown.
                error=f"{type(exc).__name__}: {exc}"[:500],
                model=model,
                latency_ms=round((time.perf_counter() - started) * 1000),
            )
        )
        session.commit()
        raise
    query = Query(
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        index_version_id=index.version_id if index else None,
        question=question,
        search_query=rewrite.question,
        answer=answer.text,
        outcome="answered" if answer.answered else "no_answer",
        citations=[asdict(citation) for citation in answer.citations],
        model=model,
        latency_ms=round((time.perf_counter() - started) * 1000),
        tokens_in=answer.tokens_in + rewrite.tokens_in,
        tokens_out=answer.tokens_out + rewrite.tokens_out,
    )
    session.add(query)
    conversations.touch(session, conversation_id)
    session.flush()
    return query, answer


def list_queries(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID,
    limit: int,
    before: UUID | None = None,
    conversation_id: UUID | None = None,
) -> Sequence[Query]:
    """One person's own questions, newest first, without the ones that failed. `before` is
    the ID of the oldest one seen."""
    statement = (
        select(Query)
        .where(Query.tenant_id == tenant_id, Query.user_id == user_id, Query.outcome != "error")
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(limit)
    )
    if conversation_id is not None:
        statement = statement.where(Query.conversation_id == conversation_id)
    if before is not None:
        seen = select(Query.created_at, Query.id).where(
            Query.id == before, Query.tenant_id == tenant_id, Query.user_id == user_id
        )
        statement = statement.where(tuple_(Query.created_at, Query.id) < seen.scalar_subquery())
    return session.scalars(statement).all()


def count_outcomes(session: Session, *, tenant_id: UUID, days: int) -> dict[str, int]:
    rows = session.execute(
        select(Query.outcome, func.count())
        .where(Query.tenant_id == tenant_id, Query.created_at > func.now() - timedelta(days=days))
        .group_by(Query.outcome)
    )
    return {"answered": 0, "no_answer": 0, "error": 0} | {outcome: n for outcome, n in rows}


def list_asked(
    session: Session,
    *,
    tenant_id: UUID,
    days: int,
    outcome: str | None,
    before: UUID | None,
    limit: int,
) -> list[tuple[Query, User]]:
    """Everyone's questions in a tenant with who asked them, newest first."""
    statement = (
        select(Query, User)
        .join(User, User.id == Query.user_id)
        .where(Query.tenant_id == tenant_id, Query.created_at > func.now() - timedelta(days=days))
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(limit)
    )
    if outcome is not None:
        statement = statement.where(Query.outcome == outcome)
    if before is not None:
        seen = select(Query.created_at, Query.id).where(
            Query.id == before, Query.tenant_id == tenant_id
        )
        statement = statement.where(tuple_(Query.created_at, Query.id) < seen.scalar_subquery())
    return [(query, user) for query, user in session.execute(statement)]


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
