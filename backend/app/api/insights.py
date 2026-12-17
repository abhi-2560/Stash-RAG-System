"""What people in a tenant have been asking. For its org admins, and the super admin."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.rag import service as rag

router = APIRouter(prefix="/tenants/{tenant_slug}/insights", tags=["insights"])

CanSee = Annotated[TenantContext, Depends(require_tenant("insights:read"))]
Outcome = Literal["answered", "no_answer", "error"]
Days = Annotated[int, Query(ge=1, le=365)]


class SummaryOut(ApiModel):
    answered: int
    no_answer: int
    error: int
    not_helpful: int  # these are among the answered


class AskedQuestionOut(ApiModel):
    """A question and who asked it, but not why it failed. The answer is included only if
    the person marked it as not helpful, which tells them that their admins will see it."""

    id: UUID
    question: str
    # For a follow-up, the full question it stood for.
    search_query: str | None
    outcome: Outcome
    created_at: datetime
    by_super_admin: bool
    # Both null for the super admin, who is not one of the organization's people.
    asker_name: str | None
    asker_email: str | None
    rating: Literal[-1, 1] | None
    comment: str | None
    answer: str | None


@router.get("")
def get_summary(tenant: CanSee, session: DbSession, days: Days = 30) -> SummaryOut:
    """How many questions were asked in the last `days` days, by how they ended."""
    return SummaryOut(
        **rag.count_outcomes(session, tenant_id=tenant.tenant_id, days=days),
        not_helpful=rag.count_not_helpful(session, tenant_id=tenant.tenant_id, days=days),
    )


@router.get("/questions")
def list_questions(
    tenant: CanSee,
    session: DbSession,
    days: Days = 30,
    outcome: Outcome | None = None,
    not_helpful: Annotated[bool, Query(alias="notHelpful")] = False,
    before: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> list[AskedQuestionOut]:
    """Everyone's questions, newest first. For older ones, pass the ID of the last one as
    `before`."""
    rows = rag.list_asked(
        session,
        tenant_id=tenant.tenant_id,
        days=days,
        outcome=outcome,
        not_helpful=not_helpful,
        before=before,
        limit=limit,
    )
    return [
        AskedQuestionOut(
            id=query.id,
            question=query.question,
            search_query=query.search_query,
            outcome=query.outcome,
            created_at=query.created_at,
            by_super_admin=user.persona == "super_admin",
            asker_name=None if user.persona == "super_admin" else user.name,
            asker_email=None if user.persona == "super_admin" else user.email,
            rating=feedback.rating if feedback else None,
            comment=feedback.comment if feedback else None,
            answer=query.answer if feedback and feedback.rating == -1 else None,
        )
        for query, user, feedback in rows
    ]
