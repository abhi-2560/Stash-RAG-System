from typing import Literal
from uuid import UUID

from fastapi import APIRouter

from app.api.schemas import ApiModel
from app.auth.dependencies import CurrentUser, DbSession
from app.db.models import Tenant

router = APIRouter(tags=["me"])

Persona = Literal["super_admin", "org_admin", "org_member"]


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
