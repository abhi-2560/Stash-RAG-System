from uuid import UUID

from fastapi import APIRouter

from app.api.schemas import ApiModel
from app.auth.dependencies import CurrentUser, DbSession
from app.tenants import service as tenants

router = APIRouter(tags=["me"])


class MembershipOut(ApiModel):
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: str


class MeOut(ApiModel):
    id: UUID
    email: str
    is_super_admin: bool
    memberships: list[MembershipOut]


@router.get("/me")
def get_me(user: CurrentUser, session: DbSession) -> MeOut:
    """Who is signed in. No memberships means "no access yet", unless super admin."""
    return MeOut(
        id=user.id,
        email=user.email,
        is_super_admin=user.is_super_admin,
        memberships=[
            MembershipOut(
                tenant_id=tenant.id, tenant_slug=tenant.slug, tenant_name=tenant.name, role=role
            )
            for tenant, role in tenants.list_user_tenants(session, user.id)
        ],
    )
