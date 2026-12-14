import logging
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.config import get_gemini_settings
from app.providers.llm import GeminiClient, LLMClient, LLMError, LLMUnavailable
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


class CitationOut(ApiModel):
    marker: str
    document_id: UUID
    doc_title: str
    page: int | None
    snippet: str


class QueryOut(ApiModel):
    id: UUID
    answer: str
    answered: bool
    citations: list[CitationOut]
    latency_ms: int


@router.post("/query")
def ask(
    body: QueryIn,
    tenant: Annotated[TenantContext, Depends(require_tenant("query:run"))],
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
        )
    except LLMUnavailable as exc:
        logger.warning("query failed: %s", exc)
        raise HTTPException(503, "The AI service is busy. Try again in a minute.") from exc
    except LLMError as exc:
        logger.error("query failed: %s", exc)
        raise HTTPException(502, "The AI service could not answer this question.") from exc

    session.commit()
    return QueryOut(
        id=query.id,
        answer=answer.text,
        answered=answer.answered,
        citations=[CitationOut.model_validate(c) for c in answer.citations],
        latency_ms=query.latency_ms,
    )
