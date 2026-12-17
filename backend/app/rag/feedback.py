"""Whether an answer helped, according to the person who asked. Callers commit."""

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Query, QueryFeedback


def rate(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID,
    query_id: UUID,
    rating: int | None,
    comment: str | None,
) -> bool:
    """Set, change, or (with None) take back a rating. False if this isn't an answer to this
    person's own question."""
    own = session.scalar(
        select(Query.id).where(
            Query.id == query_id,
            Query.tenant_id == tenant_id,
            Query.user_id == user_id,
            Query.outcome == "answered",
        )
    )
    if own is None:
        return False
    if rating is None:
        session.execute(
            delete(QueryFeedback).where(
                QueryFeedback.tenant_id == tenant_id, QueryFeedback.query_id == query_id
            )
        )
        return True
    session.execute(
        insert(QueryFeedback)
        .values(
            tenant_id=tenant_id, query_id=query_id, user_id=user_id, rating=rating, comment=comment
        )
        .on_conflict_do_update(
            index_elements=["tenant_id", "query_id"],
            set_={"rating": rating, "comment": comment, "updated_at": func.now()},
        )
    )
    return True


def ratings(session: Session, *, tenant_id: UUID, query_ids: list[UUID]) -> dict[UUID, int]:
    rows = session.execute(
        select(QueryFeedback.query_id, QueryFeedback.rating).where(
            QueryFeedback.tenant_id == tenant_id, QueryFeedback.query_id.in_(query_ids)
        )
    )
    return {query_id: rating for query_id, rating in rows}
