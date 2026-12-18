"""People in a tenant: members, personas, invitations, and disabling.

Org admins use the routes here, for their own tenant. The super admin's /admin routes call the
same functions, except disabling, which only org admins may do.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy.orm import Session

from app.api.schemas import ApiModel
from app.auth.clerk import ClerkApi, ClerkRejected, ClerkUnavailable, get_clerk_api
from app.auth.dependencies import DbSession, TenantContext, require_tenant
from app.config import get_settings
from app.db.models import Invitation, User
from app.tenants import service as tenants

OrgPersona = Literal["org_admin", "org_member"]
UserStatus = Literal["active", "disabled"]

NOT_A_MEMBER = "This person isn't a member."


class MemberIn(ApiModel):
    persona: OrgPersona


class StatusIn(ApiModel):
    status: UserStatus


class MemberOut(ApiModel):
    user_id: UUID
    email: str
    name: str | None
    persona: OrgPersona
    status: UserStatus
    last_seen_at: datetime | None


class InvitationIn(ApiModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    persona: OrgPersona


class InvitationOut(ApiModel):
    """An invitation as an org admin sees it. Nothing here may depend on whether the person
    is known to the platform or to Clerk."""

    id: UUID
    email: str
    persona: OrgPersona
    expired: bool
    expires_at: datetime
    created_at: datetime


class AdminInvitationOut(InvitationOut):
    # Whether Clerk emailed a sign-up link. Without one, the person signs in to join.
    emailed: bool


class InvitationCreatedOut(AdminInvitationOut):
    # Why no email was sent, in Clerk's words.
    email_problem: str | None


# --- Shared with /admin ---


def member_out(user: User) -> MemberOut:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        name=user.name,
        persona=user.persona,
        status=user.status,
        last_seen_at=user.last_seen_at,
    )


def invitation_out(invitation: Invitation, now: datetime) -> AdminInvitationOut:
    return AdminInvitationOut(
        id=invitation.id,
        email=invitation.email,
        persona=invitation.persona,
        emailed=invitation.clerk_invitation_id is not None,
        expired=tenants.is_expired(invitation, now),
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
    )


def list_members(session: Session, tenant_id: UUID) -> list[MemberOut]:
    return [member_out(user) for user in tenants.list_members(session, tenant_id)]


def member_of(session: Session, tenant_id: UUID, user_id: UUID) -> User:
    user = tenants.get_user(session, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise HTTPException(404, NOT_A_MEMBER)
    return user


def change_persona(
    session: Session, *, tenant_id: UUID, user_id: UUID, persona: OrgPersona, actor_id: UUID
) -> MemberOut:
    user = member_of(session, tenant_id, user_id)
    previous = user.persona
    try:
        tenants.set_persona(session, user, persona)
    except tenants.LastOrgAdmin as exc:
        raise HTTPException(409, "The organization needs at least one active org admin.") from exc
    if previous != persona:
        tenants.record_audit(
            session,
            actor_user_id=actor_id,
            tenant_id=tenant_id,
            action="user.persona_change",
            target_type="user",
            target_id=str(user.id),
            details={"from": previous, "to": persona},
        )
    session.commit()
    return member_out(user)


def list_invitations(session: Session, tenant_id: UUID) -> list[AdminInvitationOut]:
    now = datetime.now(UTC)
    return [invitation_out(i, now) for i in tenants.list_invitations(session, tenant_id)]


def invite(
    session: Session,
    clerk: ClerkApi,
    *,
    tenant_id: UUID,
    body: InvitationIn,
    actor_id: UUID,
    reveal: bool = False,
) -> InvitationCreatedOut:
    """Save the invitation and have Clerk email a sign-up link. If Clerk refuses, usually
    because the person already has a Clerk account, the invitation is kept without an
    email: signing in with that email is enough to join.

    Clerk is asked every time, also for people we know it will refuse, so that they can't
    be told apart by timing or by what happens during an outage."""
    old_links = tenants.expire_old_invitations(session, tenant_id=tenant_id, email=body.email)
    try:
        invitation = tenants.create_invitation(
            session,
            tenant_id=tenant_id,
            email=body.email,
            persona=body.persona,
            invited_by=actor_id,
            reveal=reveal,
        )
    except tenants.AlreadyMember as exc:
        raise HTTPException(409, "This person is already a member.") from exc
    except tenants.AlreadyHasAccount as exc:
        raise HTTPException(409, "This person already has an account.") from exc
    except tenants.AlreadyInvited as exc:
        raise HTTPException(409, "This person already has an open invitation.") from exc

    email_problem = None
    try:
        for clerk_id in old_links:
            clerk.revoke_invitation(clerk_id)
        invitation.clerk_invitation_id = clerk.invite(
            invitation.email,
            redirect_url=f"{get_settings().app_url}/sign-up",
            expires_in_days=tenants.INVITATION_LIFETIME.days,
        )
    except ClerkRejected as exc:
        email_problem = str(exc)
    except ClerkUnavailable as exc:
        session.rollback()
        raise HTTPException(503, "The invitation email couldn't be sent. Try again.") from exc

    tenants.record_audit(
        session,
        actor_user_id=actor_id,
        tenant_id=tenant_id,
        action="invitation.create",
        target_type="invitation",
        target_id=str(invitation.id),
        details={
            "email": invitation.email,
            "persona": invitation.persona,
            "emailed": invitation.clerk_invitation_id is not None,
        },
    )
    try:
        session.commit()
    except Exception:
        # Saving failed after Clerk sent the email: its link must not outlive this.
        if invitation.clerk_invitation_id:
            clerk.revoke_invitation(invitation.clerk_invitation_id)
        raise
    out = invitation_out(invitation, datetime.now(UTC))
    return InvitationCreatedOut(**out.model_dump(), email_problem=email_problem)


def revoke(
    session: Session, clerk: ClerkApi, *, tenant_id: UUID, invitation_id: UUID, actor_id: UUID
) -> None:
    """Cancel the invitation, and the link Clerk emailed for it."""
    invitation = tenants.get_open_invitation(
        session, tenant_id=tenant_id, invitation_id=invitation_id
    )
    if invitation is None:
        raise HTTPException(404, "There is no open invitation with this ID.")
    if invitation.clerk_invitation_id:
        try:
            clerk.revoke_invitation(invitation.clerk_invitation_id)
        except ClerkUnavailable as exc:
            session.rollback()
            raise HTTPException(503, "The invitation couldn't be cancelled. Try again.") from exc
    tenants.revoke_invitation(invitation)
    tenants.record_audit(
        session,
        actor_user_id=actor_id,
        tenant_id=tenant_id,
        action="invitation.revoke",
        target_type="invitation",
        target_id=str(invitation_id),
    )
    session.commit()


# --- Routes for org admins ---

router = APIRouter(prefix="/tenants/{tenant_slug}", tags=["members"])

CanManage = Annotated[TenantContext, Depends(require_tenant("members:manage"))]
CanDisable = Annotated[TenantContext, Depends(require_tenant("members:disable"))]
Clerk = Annotated[ClerkApi, Depends(get_clerk_api)]


@router.get("/members")
def get_members(tenant: CanManage, session: DbSession) -> list[MemberOut]:
    """Everyone in the organization, including disabled people."""
    return list_members(session, tenant.tenant_id)


@router.put("/members/{user_id}")
def set_persona(user_id: UUID, body: MemberIn, tenant: CanManage, session: DbSession) -> MemberOut:
    """Make a member an org admin, or an org admin a member. The last active org admin
    can't be made a member."""
    return change_persona(
        session,
        tenant_id=tenant.tenant_id,
        user_id=user_id,
        persona=body.persona,
        actor_id=tenant.user_id,
    )


@router.put("/members/{user_id}/status")
def set_status(user_id: UUID, body: StatusIn, tenant: CanDisable, session: DbSession) -> MemberOut:
    """Disable someone, who loses access at once, or let them back in. Nobody can disable
    themselves or the last active org admin."""
    user = member_of(session, tenant.tenant_id, user_id)
    try:
        changed = tenants.set_status(session, user, body.status, by=tenant.user_id)
    except tenants.CannotDisableSelf as exc:
        raise HTTPException(409, "You can't disable your own account.") from exc
    except tenants.LastOrgAdmin as exc:
        raise HTTPException(409, "The organization needs at least one active org admin.") from exc
    if changed:
        tenants.record_audit(
            session,
            actor_user_id=tenant.user_id,
            tenant_id=tenant.tenant_id,
            action="user.disable" if body.status == "disabled" else "user.enable",
            target_type="user",
            target_id=str(user.id),
        )
    session.commit()
    session.refresh(user)
    return member_out(user)


@router.get("/invitations")
def get_invitations(tenant: CanManage, session: DbSession) -> list[InvitationOut]:
    """Invitations not yet accepted or cancelled, including expired ones."""
    return [org_view(i) for i in list_invitations(session, tenant.tenant_id)]


def org_view(invitation: AdminInvitationOut) -> InvitationOut:
    return InvitationOut(**invitation.model_dump(include=set(InvitationOut.model_fields)))


@router.post("/invitations", status_code=201)
def create_invitation(
    body: InvitationIn, tenant: CanManage, session: DbSession, clerk: Clerk
) -> InvitationOut:
    """Clerk emails the person a sign-up link. They join this organization when they first
    sign in with this email."""
    created = invite(session, clerk, tenant_id=tenant.tenant_id, body=body, actor_id=tenant.user_id)
    return org_view(created)


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: UUID, tenant: CanManage, session: DbSession, clerk: Clerk
) -> None:
    revoke(
        session,
        clerk,
        tenant_id=tenant.tenant_id,
        invitation_id=invitation_id,
        actor_id=tenant.user_id,
    )
