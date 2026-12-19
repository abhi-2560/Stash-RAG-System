from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter

from app.api.schemas import ApiModel
from app.auth.dependencies import CurrentUser, DbSession
from app.auth.permissions import PERSONA_PERMISSIONS, SUPER_ADMIN_PERMISSIONS
from app.db.models import Tenant

router = APIRouter(tags=["me"])

Persona = Literal["super_admin", "org_admin", "org_member"]
UserStatus = Literal["active", "disabled"]


class TenantRef(ApiModel):
    id: UUID
    slug: str
    name: str
    status: Literal["active", "suspended"]


class MeOut(ApiModel):
    id: UUID
    email: str
    name: str | None
    persona: Persona
    tenant: TenantRef | None


class ProfileOut(MeOut):
    clerk_user_id: str
    avatar_url: str | None
    status: UserStatus
    permissions: list[str]
    created_at: datetime
    last_seen_at: datetime | None


@router.get("/me")
def get_me(user: CurrentUser, session: DbSession) -> MeOut:
    """Who is signed in, and their tenant. Only the super admin has none."""
    tenant = session.get(Tenant, user.tenant_id) if user.tenant_id else None
    return MeOut(
        id=user.id,
        email=user.email,
        name=user.name,
        persona=user.persona,
        tenant=TenantRef.model_validate(tenant) if tenant else None,
    )


@router.get("/me/profile")
def get_profile(user: CurrentUser, session: DbSession) -> ProfileOut:
    """Full profile details for the signed-in user."""
    tenant = session.get(Tenant, user.tenant_id) if user.tenant_id else None
    perms = (
        SUPER_ADMIN_PERMISSIONS
        if user.persona == "super_admin"
        else PERSONA_PERMISSIONS[user.persona]
    )
    return ProfileOut(
        id=user.id,
        clerk_user_id=user.clerk_user_id,
        email=user.email,
        name=user.name,
        avatar_url=user.avatar_url,
        persona=user.persona,
        status=user.status,
        tenant=TenantRef.model_validate(tenant) if tenant else None,
        permissions=sorted(perms),
        created_at=user.created_at,
        last_seen_at=user.last_seen_at,
    )
