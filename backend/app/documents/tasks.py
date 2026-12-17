"""Background jobs for documents."""

import logging
from functools import lru_cache
from uuid import UUID

from procrastinate import JobContext, RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.orm import Session

from app.config import get_gemini_settings
from app.db.session import get_engine
from app.db.tenancy import scope_to_tenant
from app.documents.ingestion import ingest, mark_failed
from app.documents.parsing import UnreadableDocument
from app.providers.llm import GeminiClient, LLMClient, LLMQuotaExhausted, LLMUnavailable
from app.providers.storage import get_storage
from app.worker import app

logger = logging.getLogger(__name__)

RETRIES = 3


@lru_cache
def get_patient_llm() -> LLMClient:
    """Waits out per-minute rate limits instead of failing the job."""
    settings = get_gemini_settings()
    key = settings.gemini_api_key.get_secret_value()
    # 12 growing waits add up to about 4 minutes, enough when several files share the limit.
    return GeminiClient(key, retries=12, max_wait=70, base_url=settings.gemini_base_url)


@app.task(
    name="ingest_document",
    pass_context=True,
    # Waits of 5, 25, and 125 seconds.
    retry=RetryStrategy(
        max_attempts=RETRIES, exponential_wait=5, retry_exceptions=[LLMUnavailable]
    ),
)
def ingest_document(context: JobContext, *, tenant_id: str, document_id: str) -> None:
    ids = {"tenant_id": UUID(tenant_id), "document_id": UUID(document_id)}
    with Session(get_engine()) as session:
        scope_to_tenant(session, ids["tenant_id"])
        if context.job.attempts > RETRIES:
            # Only restarts after a dead worker get this far. The file probably kills it,
            # for example by using too much memory.
            mark_failed(session, **ids, error="This file could not be processed.")
            return
        try:
            ingest(session, get_storage(), get_patient_llm(), **ids)
        except UnreadableDocument as exc:
            mark_failed(session, **ids, error=str(exc))
        except LLMQuotaExhausted:
            logger.exception("daily quota used up")
            mark_failed(
                session,
                **ids,
                error="The AI service's daily limit is used up. Try again tomorrow.",
            )
        except LLMUnavailable:
            if context.job.attempts >= RETRIES:
                mark_failed(
                    session,
                    **ids,
                    error="The AI service was unavailable. Try again in a few minutes.",
                )
            raise
        except Exception:
            mark_failed(session, **ids, error="Something went wrong while processing this file.")
            raise


def enqueue_ingestion(session: Session, *, tenant_id: UUID, document_id: UUID) -> None:
    """Queue the job in the caller's transaction: it exists only if the caller commits."""
    try:
        with session.begin_nested():
            # Asking for the connection inside the block is what creates the savepoint.
            # Without it, a duplicate job would abort the caller's whole transaction.
            connection = session.connection().connection.driver_connection
            ingest_document.configure(
                lock=str(document_id),  # never two jobs for one document at a time
                queueing_lock=str(document_id),  # and never two waiting
                connection=connection,
            ).defer(tenant_id=str(tenant_id), document_id=str(document_id))
    except AlreadyEnqueued:
        pass
