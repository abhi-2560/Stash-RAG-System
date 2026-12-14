"""Platform management, super admin only. Every change is written to the audit log.

Nothing here can create a super admin: roles are limited to org_admin and user, and
unknown fields are rejected.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from app.api.schemas import ApiModel
from app.auth.dependencies import DbSession, SuperAdmin, get_super_admin
from app.db.models import Tenant
from app.documents import indexes
from app.documents import service as documents
from app.evals.dataset import holds_evals
from app.providers.storage import Storage, get_storage
from app.rag import service as rag
from app.tenants import service as tenants

# The router-level check also covers any route added later without a SuperAdmin argument.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(get_super_admin)])

Role = Literal["org_admin", "user"]


class TenantIn(ApiModel):
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=63)
    name: str = Field(min_length=1, max_length=200)


class TenantNameIn(ApiModel):
    name: str = Field(min_length=1, max_length=200)


class TenantOut(ApiModel):
    id: UUID
    slug: str
    name: str


class UserOut(ApiModel):
    id: UUID
    email: str
    is_super_admin: bool
    tenant_count: int


class MemberIn(ApiModel):
    role: Role


class MemberOut(ApiModel):
    user_id: UUID
    email: str
    role: Role


def tenant_from_path(tenant_slug: str, session: DbSession) -> Tenant:
    tenant = tenants.get_tenant(session, tenant_slug)
    if tenant is None:
        raise HTTPException(404, "This organization doesn't exist.")
    return tenant


TenantFromPath = Annotated[Tenant, Depends(tenant_from_path)]


@router.get("/users")
def list_users(session: DbSession) -> list[UserOut]:
    """Everyone who has signed in, including people with no tenant yet."""
    return [
        UserOut(
            id=user.id, email=user.email, is_super_admin=user.is_super_admin, tenant_count=count
        )
        for user, count in tenants.list_users(session)
    ]


@router.get("/tenants")
def list_tenants(session: DbSession) -> list[TenantOut]:
    return [TenantOut.model_validate(tenant) for tenant in tenants.list_tenants(session)]


@router.post("/tenants", status_code=201)
def create_tenant(body: TenantIn, admin: SuperAdmin, session: DbSession) -> TenantOut:
    tenant = tenants.create_tenant(session, slug=body.slug, name=body.name)
    if tenant is None:
        raise HTTPException(409, "That address is already taken. Choose another.")
    tenants.record_audit(
        session, actor_user_id=admin.id, tenant_id=tenant.id, action="tenant:create"
    )
    session.commit()
    return TenantOut.model_validate(tenant)


@router.patch("/tenants/{tenant_slug}")
def rename_tenant(
    body: TenantNameIn, tenant: TenantFromPath, admin: SuperAdmin, session: DbSession
) -> TenantOut:
    """The slug stays, so links keep working."""
    tenants.record_audit(
        session,
        actor_user_id=admin.id,
        tenant_id=tenant.id,
        action="tenant:rename",
        target=f"{tenant.name} -> {body.name}",
    )
    tenant.name = body.name
    session.commit()
    return TenantOut.model_validate(tenant)


@router.delete("/tenants/{tenant_slug}", status_code=204)
def delete_tenant(
    tenant: TenantFromPath,
    admin: SuperAdmin,
    session: DbSession,
    storage: Annotated[Storage, Depends(get_storage)],
) -> None:
    """Delete the tenant with its documents, questions, and memberships. Its members keep
    their accounts."""
    if holds_evals(session, tenant.id):
        raise HTTPException(409, "This organization holds the eval data and can't be deleted.")
    tenant_id = tenant.id
    tenants.record_audit(
        session,
        actor_user_id=admin.id,
        tenant_id=None,
        action="tenant:delete",
        target=f"{tenant.slug} ({tenant.name})",
    )
    rag.delete_tenant_queries(session, tenant_id)
    documents.delete_tenant_documents(session, tenant_id)
    indexes.delete_index_versions(session, tenant_id)
    tenants.delete_tenant(session, tenant)
    session.commit()
    documents.delete_tenant_files(storage, tenant_id)


@router.get("/tenants/{tenant_slug}/members")
def list_members(tenant: TenantFromPath, session: DbSession) -> list[MemberOut]:
    return [
        MemberOut(user_id=user.id, email=user.email, role=role)
        for user, role in tenants.list_members(session, tenant.id)
    ]


@router.put("/tenants/{tenant_slug}/members/{user_id}")
def set_member(
    user_id: UUID, body: MemberIn, tenant: TenantFromPath, admin: SuperAdmin, session: DbSession
) -> MemberOut:
    user = tenants.get_user(session, user_id)
    if user is None:
        raise HTTPException(404, "This person doesn't exist.")
    tenants.set_member(session, tenant_id=tenant.id, user_id=user.id, role=body.role)
    tenants.record_audit(
        session,
        actor_user_id=admin.id,
        tenant_id=tenant.id,
        action="member:set",
        target=f"{user.id} {body.role}",
    )
    session.commit()
    return MemberOut(user_id=user.id, email=user.email, role=body.role)


@router.delete("/tenants/{tenant_slug}/members/{user_id}", status_code=204)
def remove_member(
    user_id: UUID, tenant: TenantFromPath, admin: SuperAdmin, session: DbSession
) -> None:
    if not tenants.remove_member(session, tenant_id=tenant.id, user_id=user_id):
        raise HTTPException(404, "This person isn't a member.")
    tenants.record_audit(
        session,
        actor_user_id=admin.id,
        tenant_id=tenant.id,
        action="member:remove",
        target=str(user_id),
    )
    session.commit()
