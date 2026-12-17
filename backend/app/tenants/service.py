"""Tenants, users, invitations, and the audit log. Callers commit.

Tenants and users are never deleted. A person belongs to at most one tenant, for good:
their row is created when they accept an invitation, and its tenant never changes.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Invitation, Tenant, User

OrgPersona = Literal["org_admin", "org_member"]
TenantStatus = Literal["active", "suspended"]
UserStatus = Literal["active", "disabled"]

INVITATION_LIFETIME = timedelta(days=7)


class AlreadyHasAccount(Exception):
    """Someone with this email already belongs to a tenant, or is the super admin. Only for
    the super admin to see."""


class AlreadyMember(Exception):
    """Someone with this email already belongs to the inviting tenant."""


class AlreadyInvited(Exception):
    """This email already has an open invitation."""


class LastOrgAdmin(Exception):
    """The change would leave the tenant without an active org admin."""


class CannotDisableSelf(Exception):
    """Nobody can disable their own account."""


# --- Users ---


def get_user(session: Session, user_id: UUID) -> User | None:
    return session.get(User, user_id)


def get_user_by_clerk_id(session: Session, clerk_user_id: str) -> User | None:
    return session.scalar(select(User).where(User.clerk_user_id == clerk_user_id))


def accept_invitation(
    session: Session,
    *,
    clerk_user_id: str,
    email: str,
    name: str | None = None,
    avatar_url: str | None = None,
) -> User | None:
    """Create the user from their open invitation, or return None if they have none. If
    several organizations invited them, the one whose invitation was emailed wins, then the
    oldest.
    """
    email = email.lower()
    # One at a time per email: otherwise two first requests at once could each take a
    # different organization's invitation.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"invitee:{email}"))))
    if existing := get_user_by_clerk_id(session, clerk_user_id):
        return existing
    if session.scalar(select(User.id).where(User.email == email)) is not None:
        return None
    invitation = session.scalar(
        select(Invitation)
        .where(
            Invitation.email == email,
            Invitation.status == "pending",
            Invitation.expires_at > func.now(),
        )
        .order_by(Invitation.clerk_invitation_id.is_(None), Invitation.created_at, Invitation.id)
        .limit(1)
        .with_for_update()
    )
    if invitation is None:
        return None

    session.execute(
        insert(User)
        .values(
            clerk_user_id=clerk_user_id,
            tenant_id=invitation.tenant_id,
            persona=invitation.persona,
            email=email,
            name=name,
            avatar_url=avatar_url,
        )
        .on_conflict_do_nothing(index_elements=["clerk_user_id"])
    )
    user = session.scalars(select(User).where(User.clerk_user_id == clerk_user_id)).one()
    invitation.status = "accepted"
    invitation.accepted_by = user.id
    invitation.accepted_at = func.now()
    record_audit(
        session,
        actor_user_id=user.id,
        tenant_id=invitation.tenant_id,
        action="invitation.accept",
        target_type="invitation",
        target_id=str(invitation.id),
    )
    return user


def mark_seen(session: Session, user: User, now: datetime) -> None:
    """At most about once an hour, so most requests write nothing."""
    if user.last_seen_at is None or now - user.last_seen_at > timedelta(hours=1):
        user.last_seen_at = now


def list_members(session: Session, tenant_id: UUID) -> Sequence[User]:
    return session.scalars(
        select(User).where(User.tenant_id == tenant_id).order_by(User.email, User.id)
    ).all()


def set_persona(session: Session, user: User, persona: OrgPersona) -> None:
    """Make an org user an org admin or a member. Refuses to leave the tenant without an
    active org admin."""
    if user.persona == persona:
        return
    if persona == "org_member":
        _check_not_last_admin(session, user)
    user.persona = persona


def set_status(session: Session, user: User, status: UserStatus, *, by: UUID) -> bool:
    """Disable or re-enable someone. Returns whether anything changed. The caller has
    checked that `by` is an org admin of the same tenant."""
    if user.status == status:
        return False
    if status == "disabled":
        if user.id == by:
            raise CannotDisableSelf
        if user.persona == "org_admin":
            _check_not_last_admin(session, user)
        user.status, user.disabled_by, user.disabled_at = "disabled", by, func.now()
    else:
        user.status, user.disabled_by, user.disabled_at = "active", None, None
    return True


def _check_not_last_admin(session: Session, user: User) -> None:
    # Locks the tenant's active org admins, so two concurrent changes can't both pass.
    admins = session.scalars(
        select(User.id)
        .where(
            User.tenant_id == user.tenant_id,
            User.persona == "org_admin",
            User.status == "active",
        )
        .with_for_update()
    ).all()
    if list(admins) == [user.id]:
        raise LastOrgAdmin


# --- Tenants ---


def get_tenant(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))


def list_tenants(session: Session) -> Sequence[Tenant]:
    return session.scalars(select(Tenant).order_by(Tenant.name, Tenant.id)).all()


def platform_counts(session: Session) -> dict[str, int]:
    def count(model: type, *where) -> int:
        return session.scalar(select(func.count()).select_from(model).where(*where)) or 0

    return {
        "active_tenants": count(Tenant, Tenant.status == "active"),
        "suspended_tenants": count(Tenant, Tenant.status == "suspended"),
        "people": count(User, User.persona != "super_admin"),
        # A function, because row-level security hides other tenants' documents from the app.
        "documents": session.scalar(select(func.platform_document_count())) or 0,
    }


def create_tenant(
    session: Session,
    *,
    slug: str,
    name: str,
    created_by: UUID | None = None,
    tenant_id: UUID | None = None,
) -> Tenant | None:
    """Return None if the slug is taken. The eval tooling passes a fixed tenant_id."""
    values = {"slug": slug, "name": name, "created_by": created_by}
    tenant_id = session.scalar(
        insert(Tenant)
        .values(**values, **({"id": tenant_id} if tenant_id else {}))
        .on_conflict_do_nothing(index_elements=["slug"])
        .returning(Tenant.id)
    )
    return session.get(Tenant, tenant_id) if tenant_id else None


# --- Invitations ---


def list_invitations(session: Session, tenant_id: UUID) -> Sequence[Invitation]:
    """Open invitations, including ones that expired without being accepted."""
    return session.scalars(
        select(Invitation)
        .where(Invitation.tenant_id == tenant_id, Invitation.status == "pending")
        .order_by(Invitation.created_at.desc(), Invitation.id)
    ).all()


def is_expired(invitation: Invitation, now: datetime) -> bool:
    return invitation.status == "expired" or (
        invitation.status == "pending" and invitation.expires_at <= now
    )


def create_invitation(
    session: Session,
    *,
    tenant_id: UUID,
    email: str,
    persona: OrgPersona,
    invited_by: UUID,
    reveal: bool = False,
) -> Invitation:
    """Whether the email is known outside this tenant decides nothing here, unless `reveal`
    is set: that is for the super admin, who may be told. An invitation for someone who
    already has an account is saved like any other, and can never be accepted."""
    email = email.lower()
    member_of = session.execute(select(User.tenant_id).where(User.email == email)).first()
    if reveal:
        if member_of is not None:
            raise AlreadyHasAccount
        open_anywhere = select(Invitation.id).where(
            Invitation.email == email,
            Invitation.status == "pending",
            Invitation.expires_at > func.now(),
        )
        if session.scalar(open_anywhere.limit(1)) is not None:
            raise AlreadyInvited
    elif member_of is not None and member_of.tenant_id == tenant_id:
        raise AlreadyMember
    # An expired invitation no longer counts. Marking it frees the email for a new one.
    expire_old_invitations(session, tenant_id=tenant_id, email=email)
    invitation_id = session.scalar(
        insert(Invitation)
        .values(
            tenant_id=tenant_id,
            email=email,
            persona=persona,
            invited_by=invited_by,
            expires_at=func.now() + INVITATION_LIFETIME,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "email"], index_where=Invitation.status == "pending"
        )
        .returning(Invitation.id)
    )
    if invitation_id is None:
        raise AlreadyInvited
    return session.get_one(Invitation, invitation_id)


def get_open_invitation(
    session: Session, *, tenant_id: UUID, invitation_id: UUID
) -> Invitation | None:
    """A pending invitation of this tenant, locked until the caller commits."""
    return session.scalar(
        select(Invitation)
        .where(
            Invitation.id == invitation_id,
            Invitation.tenant_id == tenant_id,
            Invitation.status == "pending",
        )
        .with_for_update()
    )


def revoke_invitation(invitation: Invitation) -> None:
    invitation.status, invitation.revoked_at = "revoked", func.now()


def expire_old_invitations(session: Session, *, tenant_id: UUID, email: str) -> list[str]:
    """Mark this tenant's expired invitations for the email so. Returns the Clerk invitation
    IDs among them, whose emailed links should stop working too. Other tenants' invitations
    are not touched: they would see theirs disappear."""
    expired = session.execute(
        update(Invitation)
        .where(
            Invitation.tenant_id == tenant_id,
            Invitation.email == email.lower(),
            Invitation.status == "pending",
            Invitation.expires_at <= func.now(),
        )
        .values(status="expired")
        .returning(Invitation.clerk_invitation_id)
    )
    return [clerk_id for clerk_id in expired.scalars() if clerk_id]


# --- Audit log ---

AUDIT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "organizations": ("tenant.create", "tenant.update"),
    "people": ("user.persona_change", "user.disable", "user.enable"),
    "invitations": ("invitation.create", "invitation.accept", "invitation.revoke"),
    "documents": ("document.delete",),
    "visits": ("tenant.enter",),
}


def list_audit(
    session: Session,
    *,
    category: str | None,
    tenant_slug: str | None,
    before: int | None,
    limit: int,
) -> list[tuple[AuditLog, User, Tenant | None, str | None]]:
    """Entries newest first, each with who did it, where, and whom or what it was about.
    Without a category: every change, but not the super admin's visits, which would bury
    them."""
    statement = (
        select(AuditLog, User, Tenant)
        .join(User, User.id == AuditLog.actor_user_id)
        .outerjoin(Tenant, Tenant.id == AuditLog.tenant_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    if category is None:
        statement = statement.where(AuditLog.action.not_in(AUDIT_CATEGORIES["visits"]))
    else:
        statement = statement.where(AuditLog.action.in_(AUDIT_CATEGORIES[category]))
    if tenant_slug is not None:
        statement = statement.where(Tenant.slug == tenant_slug)
    if before is not None:
        statement = statement.where(AuditLog.id < before)
    rows = session.execute(statement).all()

    def ids(kind: str) -> set[UUID]:
        return {UUID(e.target_id) for e, _, _ in rows if e.target_type == kind and e.target_id}

    names: dict[str, str] = {}
    for model, kind in ((User, "user"), (Invitation, "invitation")):
        if wanted := ids(kind):
            found = session.execute(select(model.id, model.email).where(model.id.in_(wanted)))
            names |= {str(id_): email for id_, email in found}

    def target(entry: AuditLog) -> str | None:
        if entry.target_type == "document":
            return (entry.details or {}).get("title")
        if entry.target_type == "request":
            return entry.target_id
        return names.get(entry.target_id or "")

    return [(entry, user, tenant, target(entry)) for entry, user, tenant in rows]


def record_audit(
    session: Session,
    *,
    actor_user_id: UUID,
    tenant_id: UUID | None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
    )
