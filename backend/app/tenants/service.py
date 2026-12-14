"""Tenants, users, memberships, and the audit log. Callers commit."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Membership, Tenant, User


def get_user(session: Session, user_id: UUID) -> User | None:
    return session.get(User, user_id)


def get_user_by_clerk_id(session: Session, clerk_user_id: str) -> User | None:
    return session.scalar(select(User).where(User.clerk_user_id == clerk_user_id))


def create_user(session: Session, *, clerk_user_id: str, email: str) -> User:
    """Never a super admin: only app/seed.py can do that."""
    # Two first requests can arrive at once; the loser uses the winner's row.
    session.execute(
        insert(User)
        .values(clerk_user_id=clerk_user_id, email=email)
        .on_conflict_do_nothing(index_elements=["clerk_user_id"])
    )
    return session.scalars(select(User).where(User.clerk_user_id == clerk_user_id)).one()


def list_users(session: Session) -> list[tuple[User, int]]:
    """Everyone who has signed in, with the number of tenants they belong to."""
    rows = session.execute(
        select(User, func.count(Membership.tenant_id))
        .outerjoin(Membership, Membership.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at, User.id)
    )
    return [(user, count) for user, count in rows]


def get_tenant(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))


def list_tenants(session: Session) -> Sequence[Tenant]:
    return session.scalars(select(Tenant).order_by(Tenant.name, Tenant.id)).all()


def create_tenant(
    session: Session, *, slug: str, name: str, tenant_id: UUID | None = None
) -> Tenant | None:
    """Return None if the slug is taken."""
    values = {"slug": slug, "name": name} | ({"id": tenant_id} if tenant_id else {})
    tenant_id = session.scalar(
        insert(Tenant)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["slug"])
        .returning(Tenant.id)
    )
    return session.get(Tenant, tenant_id) if tenant_id else None


def delete_tenant(session: Session, tenant: Tenant) -> None:
    """Everything else that belongs to the tenant must be gone already. Audit entries stay,
    without their link to it."""
    session.execute(delete(Membership).where(Membership.tenant_id == tenant.id))
    session.execute(update(AuditLog).where(AuditLog.tenant_id == tenant.id).values(tenant_id=None))
    session.delete(tenant)
    session.flush()


def get_role(session: Session, *, tenant_id: UUID, user_id: UUID) -> str | None:
    return session.scalar(
        select(Membership.role).where(
            Membership.tenant_id == tenant_id, Membership.user_id == user_id
        )
    )


def list_user_tenants(session: Session, user_id: UUID) -> list[tuple[Tenant, str]]:
    rows = session.execute(
        select(Tenant, Membership.role)
        .join(Membership, Membership.tenant_id == Tenant.id)
        .where(Membership.user_id == user_id)
        .order_by(Tenant.name, Tenant.id)
    )
    return [(tenant, role) for tenant, role in rows]


def list_members(session: Session, tenant_id: UUID) -> list[tuple[User, str]]:
    rows = session.execute(
        select(User, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant_id)
        .order_by(User.email, User.id)
    )
    return [(user, role) for user, role in rows]


def set_member(session: Session, *, tenant_id: UUID, user_id: UUID, role: str) -> None:
    """Add the user to the tenant, or change the role they have there."""
    session.execute(
        insert(Membership)
        .values(tenant_id=tenant_id, user_id=user_id, role=role)
        .on_conflict_do_update(index_elements=["tenant_id", "user_id"], set_={"role": role})
    )


def remove_member(session: Session, *, tenant_id: UUID, user_id: UUID) -> bool:
    removed = session.execute(
        delete(Membership)
        .where(Membership.tenant_id == tenant_id, Membership.user_id == user_id)
        .returning(Membership.user_id)
    )
    return removed.first() is not None


def record_audit(
    session: Session,
    *,
    actor_user_id: UUID,
    tenant_id: UUID | None,
    action: str,
    target: str | None = None,
) -> None:
    session.add(
        AuditLog(actor_user_id=actor_user_id, tenant_id=tenant_id, action=action, target=target)
    )
