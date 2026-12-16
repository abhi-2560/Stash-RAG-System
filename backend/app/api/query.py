import logging
from datetime import datetime
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StringConstraints

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.config import get_gemini_settings
from app.providers.llm import GeminiClient, LLMClient, LLMError, LLMUnavailable
from app.rag import conversations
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
            created_at=row.created_at,
        )
        for row in rows
    ]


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
    question = body.question.replace("\x00", "")
    try:
        query, answer = rag.ask(
            session,
            llm,
            tenant_id=tenant.tenant_id,
            user_id=tenant.user_id,
            question=question,
            model=model,
            conversation_id=body.conversation_id,
        )
    except conversations.ConversationNotFound as exc:
        raise HTTPException(404, "This chat doesn't exist.") from exc
    except LLMUnavailable as exc:
        logger.warning("query failed: %s", exc)
        raise HTTPException(503, "The AI service is busy. Try again in a minute.") from exc
    except LLMError as exc:
        logger.error("query failed: %s", exc)
        raise HTTPException(502, "The AI service could not answer this question.") from exc

    session.commit()
    return QueryOut(
        id=query.id,
        conversation_id=query.conversation_id,
        search_query=query.search_query,
        answer=answer.text,
        answered=answer.answered,
        citations=[CitationOut.model_validate(c) for c in answer.citations],
        latency_ms=query.latency_ms,
    )
