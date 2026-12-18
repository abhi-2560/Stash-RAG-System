"""Platform management, super admin only. Every change is written to the audit log.

Nothing here can create a super admin or delete anything: personas are limited to
org_admin and org_member, unknown fields are rejected, and tenants are suspended, never
deleted.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, model_validator

from app.api import members
from app.api.members import (
    AdminInvitationOut,
    InvitationCreatedOut,
    InvitationIn,
    MemberIn,
    MemberOut,
)
from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, SuperAdmin, get_super_admin
from app.db.models import Tenant
from app.tenants import service as tenants
from app.usage import service as usage

# The router-level check also covers any route added later without a SuperAdmin argument.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(get_super_admin)])

TenantStatus = Literal["active", "suspended"]


class TenantIn(ApiModel):
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=63)
    name: str = Field(min_length=1, max_length=200)


class TenantPatchIn(ApiModel):
    """Rename, suspend, or make active again. The slug never changes, so links keep
    working."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: TenantStatus | None = None

    @model_validator(mode="after")
    def something_to_change(self) -> "TenantPatchIn":
        if self.name is None and self.status is None:
            raise ValueError("give name, status, or both")
        return self


class TenantOut(ApiModel):
    id: UUID
    slug: str
    name: str
    status: TenantStatus


def tenant_from_path(tenant_slug: str, session: DbSession) -> Tenant:
    tenant = tenants.get_tenant(session, tenant_slug)
    if tenant is None:
        raise HTTPException(404, "This organization doesn't exist.")
    return tenant


TenantFromPath = Annotated[Tenant, Depends(tenant_from_path)]


# --- Dashboard ---


class SummaryOut(ApiModel):
    active_tenants: int
    suspended_tenants: int
    people: int
    documents: int


@router.get("/summary")
def get_summary(session: DbSession) -> SummaryOut:
    """Platform-wide counts for the super admin's dashboard. No tenant's content."""
    return SummaryOut(**tenants.platform_counts(session))


# --- Usage ---


class TenantUsageOut(ApiModel):
    tenant_id: UUID
    slug: str
    name: str
    status: TenantStatus
    # As they are now.
    people: int
    documents: int
    storage_bytes: int
    # In the month asked for.
    questions: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    # Some use was of a model without a price, so cost_usd is too low.
    unpriced: bool


class UsageOut(ApiModel):
    month: str
    tenants: list[TenantUsageOut]


@router.get("/usage")
def get_usage(
    session: DbSession,
    month: Annotated[str | None, Query(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")] = None,
) -> UsageOut:
    """Each organization's size, and what its use of the model cost in one month (UTC; this
    month if none is given). Costs are list prices: a free tier charges less."""
    start = (
        datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
        if month
        else datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    )
    stop = (start + timedelta(days=32)).replace(day=1)
    return UsageOut(
        month=start.strftime("%Y-%m"),
        tenants=[TenantUsageOut(**row) for row in usage.by_tenant(session, start=start, stop=stop)],
    )


# --- Audit log ---

AuditCategory = Literal["organizations", "people", "invitations", "documents", "visits"]


class AuditEntryOut(ApiModel):
    id: int
    action: str
    created_at: datetime
    actor_email: str
    tenant_name: str | None
    # Whom or what it was about: an email, a document's title, or a visited address.
    target: str | None
    details: dict[str, Any] | None


@router.get("/audit-log")
def list_audit_log(
    session: DbSession,
    category: AuditCategory | None = None,
    tenant: str | None = None,
    before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditEntryOut]:
    """Newest first. Without a category, every change but not the super admin's visits. For
    older entries, pass the ID of the last one as `before`."""
    rows = tenants.list_audit(
        session, category=category, tenant_slug=tenant, before=before, limit=limit
    )
    return [
        AuditEntryOut(
            id=entry.id,
            action=entry.action,
            created_at=entry.created_at,
            actor_email=actor.email,
            tenant_name=where.name if where else None,
            target=target,
            details=entry.details,
        )
        for entry, actor, where, target in rows
    ]


# --- Tenants ---


@router.get("/tenants")
def list_tenants(session: DbSession) -> list[TenantOut]:
    return [TenantOut.model_validate(tenant) for tenant in tenants.list_tenants(session)]


@router.post("/tenants", status_code=201)
def create_tenant(body: TenantIn, admin: SuperAdmin, session: DbSession) -> TenantOut:
    tenant = tenants.create_tenant(session, slug=body.slug, name=body.name, created_by=admin.id)
    if tenant is None:
        raise HTTPException(409, "That address is already taken. Choose another.")
    tenants.record_audit(
        session,
        actor_user_id=admin.id,
        tenant_id=tenant.id,
        action="tenant.create",
        target_type="tenant",
        target_id=str(tenant.id),
        details={"slug": tenant.slug, "name": tenant.name},
    )
    session.commit()
    return TenantOut.model_validate(tenant)


@router.patch("/tenants/{tenant_slug}")
def update_tenant(
    body: TenantPatchIn, tenant: TenantFromPath, admin: SuperAdmin, session: DbSession
) -> TenantOut:
    changes = {
        field: {"from": getattr(tenant, field), "to": value}
        for field, value in (("name", body.name), ("status", body.status))
        if value is not None and value != getattr(tenant, field)
    }
    if changes:
        tenants.record_audit(
            session,
            actor_user_id=admin.id,
            tenant_id=tenant.id,
            action="tenant.update",
            target_type="tenant",
            target_id=str(tenant.id),
            details=changes,
        )
        for field, change in changes.items():
            setattr(tenant, field, change["to"])
        session.commit()
    return TenantOut.model_validate(tenant)


# --- Members and invitations: the same as an org admin's, without disabling ---


@router.get("/tenants/{tenant_slug}/members")
def list_members(tenant: TenantFromPath, session: DbSession) -> list[MemberOut]:
    return members.list_members(session, tenant.id)


@router.put("/tenants/{tenant_slug}/members/{user_id}")
def set_persona(
    user_id: UUID, body: MemberIn, tenant: TenantFromPath, admin: SuperAdmin, session: DbSession
) -> MemberOut:
    """Make a member an org admin, for example when the organization has none left, or an
    org admin a member."""
    return members.change_persona(
        session, tenant_id=tenant.id, user_id=user_id, persona=body.persona, actor_id=admin.id
    )


@router.get("/tenants/{tenant_slug}/invitations")
def list_invitations(tenant: TenantFromPath, session: DbSession) -> list[AdminInvitationOut]:
    """Invitations not yet accepted or cancelled, including expired ones."""
    return members.list_invitations(session, tenant.id)


@router.post("/tenants/{tenant_slug}/invitations", status_code=201)
def create_invitation(
    body: InvitationIn,
    tenant: TenantFromPath,
    admin: SuperAdmin,
    session: DbSession,
    clerk: members.Clerk,
) -> InvitationCreatedOut:
    """Clerk emails the person a sign-up link. They join this organization when they first
    sign in with this email."""
    return members.invite(
        session, clerk, tenant_id=tenant.id, body=body, actor_id=admin.id, reveal=True
    )


@router.delete("/tenants/{tenant_slug}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: UUID,
    tenant: TenantFromPath,
    admin: SuperAdmin,
    session: DbSession,
    clerk: members.Clerk,
) -> None:
    members.revoke(
        session, clerk, tenant_id=tenant.id, invitation_id=invitation_id, actor_id=admin.id
    )
