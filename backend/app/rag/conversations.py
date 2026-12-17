"""A person's chats in a tenant. Every function filters by tenant and owner. Callers commit."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Conversation, Query
from app.rag.followup import MAX_TURNS, Turn


class ConversationNotFound(Exception):
    """No conversation with this ID belongs to this person in this tenant."""


def title_from(question: str) -> str:
    title = " ".join(question.split())
    return title if len(title) <= 80 else title[:79].rstrip() + "…"


def get(
    session: Session, *, tenant_id: UUID, user_id: UUID, conversation_id: UUID
) -> Conversation | None:
    return session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == tenant_id,
            Conversation.user_id == user_id,
        )
    )


def get_or_create(
    session: Session, *, tenant_id: UUID, user_id: UUID, conversation_id: UUID | None, question: str
) -> UUID:
    """The conversation to ask in. The client chooses a new conversation's ID, so trying the
    same first question again doesn't start a second chat. Without an ID, a new one is made."""
    values = {"tenant_id": tenant_id, "user_id": user_id, "title": title_from(question)}
    if conversation_id is None:
        return session.scalars(
            insert(Conversation).values(**values).returning(Conversation.id)
        ).one()
    session.execute(
        insert(Conversation)
        .values(id=conversation_id, **values)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    owned = get(session, tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id)
    if owned is None:  # the ID is someone else's
        raise ConversationNotFound
    return conversation_id


def recent_turns(session: Session, *, tenant_id: UUID, conversation_id: UUID) -> list[Turn]:
    """The last few questions that got as far as a reply, oldest first."""
    rows = session.execute(
        select(Query.question, Query.search_query, Query.answer)
        .where(
            Query.tenant_id == tenant_id,
            Query.conversation_id == conversation_id,
            Query.outcome != "error",
        )
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(MAX_TURNS)
    ).all()
    return [Turn(search or question, answer or "") for question, search, answer in reversed(rows)]


def list_for_user(
    session: Session, *, tenant_id: UUID, user_id: UUID, limit: int, before: UUID | None
) -> Sequence[Conversation]:
    """Most recently used first. One whose only questions failed has nothing to show."""
    has_reply = (
        select(Query.id)
        .where(
            Query.tenant_id == tenant_id,
            Query.conversation_id == Conversation.id,
            Query.outcome != "error",
        )
        .exists()
    )
    statement = (
        select(Conversation)
        .where(Conversation.tenant_id == tenant_id, Conversation.user_id == user_id, has_reply)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit)
    )
    if before is not None:
        seen = select(Conversation.updated_at, Conversation.id).where(
            Conversation.id == before,
            Conversation.tenant_id == tenant_id,
            Conversation.user_id == user_id,
        )
        statement = statement.where(
            tuple_(Conversation.updated_at, Conversation.id) < seen.scalar_subquery()
        )
    return session.scalars(statement).all()


def touch(session: Session, conversation_id: UUID) -> None:
    conversation = session.get_one(Conversation, conversation_id)
    conversation.updated_at = func.now()
