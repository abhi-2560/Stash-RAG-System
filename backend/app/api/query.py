import logging
from collections.abc import AsyncGenerator, Generator
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import Field, StringConstraints

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.config import get_gemini_settings
from app.providers.llm import GeminiClient, LLMClient, LLMError, LLMUnavailable
from app.rag import conversations, feedback
from app.rag import service as rag

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tenants/{tenant_slug}", tags=["query"])


@lru_cache
def get_llm() -> LLMClient:
    """Fails fast: a person is waiting."""
    settings = get_gemini_settings()
    key = settings.gemini_api_key.get_secret_value()
    return GeminiClient(key, retries=1, max_wait=3, base_url=settings.gemini_base_url)


def get_answer_model() -> str:
    return get_gemini_settings().answer_model


class QueryIn(ApiModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True)] = Field(
        min_length=1, max_length=2000
    )
    # The chat this belongs to. For a new chat, any new UUID; left out, one is made.
    conversation_id: UUID | None = None


class CitationOut(ApiModel):
    marker: str
    document_id: UUID
    doc_title: str
    page: int | None
    snippet: str


class QueryOut(ApiModel):
    id: UUID
    conversation_id: UUID
    # What was searched for, if the question was a follow-up and had to be completed.
    search_query: str | None
    answer: str
    answered: bool
    citations: list[CitationOut]
    latency_ms: int
    rating: Literal[-1, 1] | None  # your own


class PastQueryOut(QueryOut):
    question: str
    created_at: datetime


class ConversationOut(ApiModel):
    id: UUID
    title: str
    updated_at: datetime


class ConversationIn(ApiModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True)] = Field(
        min_length=1, max_length=200
    )


CanAsk = Annotated[TenantContext, Depends(require_tenant("query:run"))]


@router.get("/conversations")
def list_conversations(
    tenant: CanAsk,
    session: DbSession,
    before: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ConversationOut]:
    """Your own chats in this tenant, most recently used first."""
    rows = conversations.list_for_user(
        session, tenant_id=tenant.tenant_id, user_id=tenant.user_id, limit=limit, before=before
    )
    return [ConversationOut.model_validate(row) for row in rows]


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: UUID, body: ConversationIn, tenant: CanAsk, session: DbSession
) -> ConversationOut:
    row = conversations.get(
        session, tenant_id=tenant.tenant_id, user_id=tenant.user_id, conversation_id=conversation_id
    )
    if row is None:
        raise HTTPException(404, "This chat doesn't exist.")
    row.title = body.title.replace("\x00", "") or row.title
    # Renaming is not using: it keeps its place in the list.
    session.commit()
    session.refresh(row)
    return ConversationOut.model_validate(row)


@router.get("/queries")
def list_queries(
    tenant: CanAsk,
    session: DbSession,
    before: UUID | None = None,
    conversation_id: Annotated[UUID | None, Query(alias="conversationId")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[PastQueryOut]:
    """Your own questions in this tenant, newest first, from one chat or all of them. Nobody
    else's, even for a super admin. For older ones, pass the ID of the last one as `before`."""
    rows = rag.list_queries(
        session,
        tenant_id=tenant.tenant_id,
        user_id=tenant.user_id,
        limit=limit,
        before=before,
        conversation_id=conversation_id,
    )
    rated = feedback.ratings(
        session, tenant_id=tenant.tenant_id, query_ids=[row.id for row in rows]
    )
    return [
        PastQueryOut(
            id=row.id,
            conversation_id=row.conversation_id,
            search_query=row.search_query,
            question=row.question,
            answer=row.answer or "",
            answered=row.outcome == "answered",
            citations=[
                CitationOut(**{name: c[name] for name in CitationOut.model_fields})
                for c in row.citations
            ],
            latency_ms=row.latency_ms or 0,
            rating=rated.get(row.id),
            created_at=row.created_at,
        )
        for row in rows
    ]


def query_out(query: Any, answer: rag.Answer) -> QueryOut:
    return QueryOut(
        id=query.id,
        conversation_id=query.conversation_id,
        search_query=query.search_query,
        answer=answer.text,
        answered=answer.answered,
        citations=[CitationOut.model_validate(c) for c in answer.citations],
        latency_ms=query.latency_ms,
        rating=None,
    )


def explain(exc: LLMError) -> HTTPException:
    """What the person is told. The details are logged, and stored with the question."""
    if isinstance(exc, LLMUnavailable):
        logger.warning("query failed: %s", exc)
        return HTTPException(503, "The AI service is busy. Try again in a minute.")
    logger.error("query failed: %s", exc)
    return HTTPException(502, "The AI service could not answer this question.")


@router.post("/query")
def ask(
    body: QueryIn,
    tenant: CanAsk,
    session: DbSession,
    llm: Annotated[LLMClient, Depends(get_llm)],
    model: Annotated[str, Depends(get_answer_model)],
) -> QueryOut:
    """Answer from the tenant's documents. [S1] in the answer refers to the citation with
    marker "S1"."""
    try:
        query, answer = rag.ask(
            session,
            llm,
            tenant_id=tenant.tenant_id,
            user_id=tenant.user_id,
            question=body.question.replace("\x00", ""),
            model=model,
            conversation_id=body.conversation_id,
        )
    except conversations.ConversationNotFound as exc:
        raise HTTPException(404, "This chat doesn't exist.") from exc
    except LLMError as exc:
        raise explain(exc) from exc
    return query_out(query, answer)


class SearchEvent(ApiModel):
    type: Literal["search"] = "search"
    search_query: str | None


class TextEvent(ApiModel):
    type: Literal["text"] = "text"
    text: str
    citations: list[CitationOut]


class DoneEvent(ApiModel):
    type: Literal["done"] = "done"
    answer: QueryOut


class ErrorEvent(ApiModel):
    type: Literal["error"] = "error"
    status: int
    detail: str


def line(event: ApiModel) -> str:
    return event.model_dump_json(by_alias=True) + "\n"


@router.post(
    "/query/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/x-ndjson": {}}}},
)
def ask_streaming(
    body: QueryIn,
    tenant: CanAsk,
    session: DbSession,
    llm: Annotated[LLMClient, Depends(get_llm)],
    model: Annotated[str, Depends(get_answer_model)],
) -> StreamingResponse:
    """Like /query, but sends the answer while it is written: one JSON object per line, with
    the type "search" (what is searched for), "text" (the next piece of the answer, and the
    citations it introduces), and at the end "done" (the same as /query returns, and what
    counts) or "error". Disconnecting stops it, and nothing is saved."""
    steps = rag.ask_steps(
        session,
        llm,
        tenant_id=tenant.tenant_id,
        user_id=tenant.user_id,
        question=body.question.replace("\x00", ""),
        model=model,
        conversation_id=body.conversation_id,
        stream=True,
    )
    try:
        next(steps)  # Started. Until here, errors still have a status code of their own.
    except conversations.ConversationNotFound as exc:
        raise HTTPException(404, "This chat doesn't exist.") from exc

    def lines() -> Generator[str]:
        try:
            while True:
                try:
                    step = next(steps)
                except StopIteration as done:
                    yield line(DoneEvent(answer=query_out(*done.value)))
                    return
                if isinstance(step, rag.Searching):
                    yield line(SearchEvent(search_query=step.search_query))
                elif isinstance(step, rag.Text):
                    cited = [CitationOut.model_validate(c) for c in step.citations]
                    yield line(TextEvent(text=step.text, citations=cited))
        except LLMError as exc:
            shown = explain(exc)
            yield line(ErrorEvent(status=shown.status_code, detail=shown.detail))
        except Exception:
            # The response has begun, so this can't become a 500 any more.
            logger.exception("streaming an answer failed")
            yield line(ErrorEvent(status=500, detail="Something went wrong. Try again."))
        finally:
            steps.close()

    return StreamingResponse(
        closing(lines()),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def closing(chunks: Generator[str]) -> AsyncGenerator[str]:
    """Runs a blocking generator in threads, and stops it as soon as the client is gone,
    which also ends the request to the model."""
    end = object()
    try:
        while (chunk := await run_in_threadpool(next, chunks, end)) is not end:
            yield chunk
    finally:
        with anyio.CancelScope(shield=True):
            await run_in_threadpool(chunks.close)


class FeedbackIn(ApiModel):
    rating: Literal[-1, 1] | None  # null takes it back
    comment: Annotated[str, StringConstraints(strip_whitespace=True)] | None = Field(
        default=None, max_length=1000
    )


@router.put("/queries/{query_id}/feedback", status_code=204)
def rate_answer(query_id: UUID, body: FeedbackIn, tenant: CanAsk, session: DbSession) -> None:
    """Say whether an answer to your own question helped. Replaces what you said before."""
    comment = (body.comment or "").replace("\x00", "") or None
    if not feedback.rate(
        session,
        tenant_id=tenant.tenant_id,
        user_id=tenant.user_id,
        query_id=query_id,
        rating=body.rating,
        comment=comment,
    ):
        raise HTTPException(404, "This answer doesn't exist.")
    session.commit()
