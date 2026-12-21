"""Answer a question from a tenant's documents."""

import logging
import time
from collections.abc import Generator, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, func, select, tuple_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Query, QueryFeedback, User
from app.documents.indexes import get_active_index
from app.providers.llm import Generation, LLMClient, LLMError, LLMUnavailable, StreamingLLM
from app.providers.vector_store import Hit, PgVectorStore
from app.rag import conversations, followup
from app.rag.fusion import fuse
from app.rag.prompt import (
    CITE_REMINDER,
    SCHEMA,
    SYSTEM,
    build_prompt,
    cited_so_far,
    extract_citations,
    plain_if_alone,
)
from app.usage import service as usage
from app.usage.metering import MeteredLLM

logger = logging.getLogger(__name__)

TOP_K = 8
# In hybrid search, how many chunks each search offers to the merge.
CANDIDATES = 30
SearchMode = Literal["vector", "hybrid"]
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


# What ask_steps yields.


@dataclass(frozen=True)
class Started:
    pass


@dataclass(frozen=True)
class Searching:
    search_query: str | None  # for a follow-up, the question it stands for


@dataclass(frozen=True)
class Text:
    """The next piece of the answer, and the sources it is the first to cite."""

    text: str
    citations: list[Citation]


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
    mode: SearchMode | None = None,
) -> list[Hit]:
    """The best chunks, best first: by meaning, or in hybrid mode by meaning and by words,
    merged. The mode is the app's setting unless given. Ends the transaction before the model
    call, so a slow one doesn't tie up a database connection."""
    mode = mode or get_settings().search_mode
    session.commit()
    vector = llm.embed_query(index.embed_model, question)
    store = PgVectorStore(session)
    where = {"tenant_id": tenant_id, "index_version_id": index.version_id}
    if mode == "hybrid":
        candidates = max(CANDIDATES, top_k)
        hits = fuse(
            store.search(**where, embedding=vector, limit=candidates),
            store.keyword_search(**where, question=question, limit=candidates),
            limit=top_k,
        )
    else:
        hits = store.search(**where, embedding=vector, limit=top_k)
    session.commit()
    return hits


def generate_answer(llm: LLMClient, *, question: str, hits: list[Hit], model: str) -> Answer:
    return _finish(answer_steps(llm, question=question, hits=hits, model=model, stream=False))


def answer_steps(
    llm: LLMClient, *, question: str, hits: list[Hit], model: str, stream: bool
) -> Generator[Text, None, Answer]:
    """Returns the answer. When streaming, first yields it piece by piece, each piece ending
    in a citation, so that nothing is shown that could still be discarded."""
    if not hits:
        return Answer(NO_ANSWER, False, [])
    prompt = build_prompt(question, hits)
    tokens_in = tokens_out = 0
    seconds = 0.0
    # The model forgets its citations in 2 to 3% of answers, mostly correct ones, so it gets
    # a second chance. An answer that still cites nothing can't be checked and is refused.
    for attempt in (prompt, prompt + CITE_REMINDER):
        if stream:
            generation = yield from _stream_attempt(llm, attempt, hits, model)
        else:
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
        text=plain_if_alone(text) if answered else NO_ANSWER,
        answered=answered,
        citations=[_citation(n, hits[n - 1]) for n in cited] if answered else [],
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        seconds=seconds,
    )


def _stream_attempt(
    llm: StreamingLLM, prompt: str, hits: list[Hit], model: str
) -> Generator[Text, None, Generation]:
    shown, sent, raw = "", 0, ""
    raw_replies = llm.stream_json(model, system=SYSTEM, prompt=prompt, schema=SCHEMA)
    while True:
        try:
            raw = next(raw_replies)
        except StopIteration as done:
            return done.value
        except LLMUnavailable:
            if not raw:
                raise
            # Gemini may say it is busy halfway through. Better a late answer than half of one:
            # ask again for all of it. It may be worded differently, and replaces this one.
            logger.warning("a streamed answer broke off; asking again")
            return llm.generate_json(model, system=SYSTEM, prompt=prompt, schema=SCHEMA)
        text, cited = cited_so_far(raw, len(hits))
        if len(text) > len(shown):
            yield Text(text[len(shown) :], [_citation(n, hits[n - 1]) for n in cited[sent:]])
            shown, sent = text, len(cited)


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
    """Answer a user's question in one of their conversations, or a new one, and save it."""
    return _finish(
        ask_steps(
            session,
            llm,
            tenant_id=tenant_id,
            user_id=user_id,
            question=question,
            model=model,
            conversation_id=conversation_id,
            stream=False,
        )
    )


def ask_steps(
    session: Session,
    llm: LLMClient,
    *,
    tenant_id: UUID,
    user_id: UUID,
    question: str,
    model: str,
    conversation_id: UUID | None = None,
    stream: bool,
) -> Generator[Started | Searching | Text, None, tuple[Query, Answer]]:
    """The steps of ask(). Started comes once the conversation is known to be theirs; the
    model's work, and its errors, come after it.

    Saves the result, also when the model fails: then the question is saved as failed and the
    error is raised. If the caller stops early, no question is saved. What the model was used
    for is recorded in every case."""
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
    yield Started()

    llm = MeteredLLM(llm)

    def spent() -> Decimal | None:
        return usage.record(session, llm, tenant_id=tenant_id, kind="question")

    rewrite = followup.Rewrite(None)
    try:
        hits: list[Hit] = []
        if index:
            rewrite = followup.rewrite(llm, turns=turns, message=question, model=model)
            yield Searching(rewrite.question)
            standalone = rewrite.question or question
            hits = retrieve(session, llm, tenant_id=tenant_id, question=standalone, index=index)
        answer = yield from answer_steps(
            llm, question=rewrite.question or question, hits=hits, model=model, stream=stream
        )
    except GeneratorExit:  # stopped by the person, or they left
        session.rollback()
        spent()
        session.commit()
        raise
    except LLMError as exc:
        session.rollback()
        spent()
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
        cost_usd=spent(),
    )
    session.add(query)
    conversations.touch(session, conversation_id)
    session.commit()
    return query, answer


def _finish[T](steps: Generator[Any, None, T]) -> T:
    """Run to the end, ignoring the steps, and return the result."""
    while True:
        try:
            next(steps)
        except StopIteration as done:
            return done.value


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


def count_not_helpful(session: Session, *, tenant_id: UUID, days: int) -> int:
    return session.scalar(
        select(func.count())
        .select_from(Query)
        .join(QueryFeedback, _FEEDBACK_OF_QUERY)
        .where(
            Query.tenant_id == tenant_id,
            Query.created_at > func.now() - timedelta(days=days),
            QueryFeedback.rating == -1,
        )
    )


_FEEDBACK_OF_QUERY = and_(
    QueryFeedback.tenant_id == Query.tenant_id, QueryFeedback.query_id == Query.id
)


def list_asked(
    session: Session,
    *,
    tenant_id: UUID,
    days: int,
    outcome: str | None,
    not_helpful: bool,
    before: UUID | None,
    limit: int,
) -> list[tuple[Query, User, QueryFeedback | None]]:
    """Everyone's questions in a tenant with who asked them and their rating, newest first."""
    statement = (
        select(Query, User, QueryFeedback)
        .join(User, User.id == Query.user_id)
        .outerjoin(QueryFeedback, _FEEDBACK_OF_QUERY)
        .where(Query.tenant_id == tenant_id, Query.created_at > func.now() - timedelta(days=days))
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(limit)
    )
    if outcome is not None:
        statement = statement.where(Query.outcome == outcome)
    if not_helpful:
        statement = statement.where(QueryFeedback.rating == -1)
    if before is not None:
        seen = select(Query.created_at, Query.id).where(
            Query.id == before, Query.tenant_id == tenant_id
        )
        statement = statement.where(tuple_(Query.created_at, Query.id) < seen.scalar_subquery())
    return [(query, user, rating) for query, user, rating in session.execute(statement)]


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
