"""FastAPI dependencies. Every route except /health uses one of:

CurrentUser                      signed in, no tenant access implied
SuperAdmin                       platform-wide routes under /admin
require_tenant("<permission>")   anything inside a tenant; the only way to get its ID
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.clerk import (
    ClerkUnavailable,
    ClerkUsers,
    InvalidToken,
    TokenVerifier,
    get_clerk_users,
    get_token_verifier,
)
from app.auth.permissions import ROLE_PERMISSIONS, SUPER_ADMIN_PERMISSIONS, Permission
from app.db.models import User
from app.db.session import get_session
from app.tenants import service as tenants

DbSession = Annotated[Session, Depends(get_session)]
bearer = HTTPBearer(auto_error=False, description="Clerk session token")


def unauthorized() -> HTTPException:
    return HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    session: DbSession,
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
    clerk_users: Annotated[ClerkUsers, Depends(get_clerk_users)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    """Verify the token and return our user row, creating it on first sign-in."""
    if credentials is None:
        raise unauthorized()
    try:
        clerk_user_id = verifier.verify(credentials.credentials)
        user = tenants.get_user_by_clerk_id(session, clerk_user_id)
        if user is None:
            email = clerk_users.primary_email(clerk_user_id)
            if email is None:
                raise HTTPException(403, "your account needs an email address")
            user = tenants.create_user(session, clerk_user_id=clerk_user_id, email=email)
            session.commit()
    except InvalidToken as exc:
        raise unauthorized() from exc
    except ClerkUnavailable as exc:
        raise HTTPException(503, "sign-in service unavailable") from exc
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_super_admin(user: CurrentUser) -> User:
    if not user.is_super_admin:
        raise HTTPException(403, "Only the super admin can do this.")
    return user


SuperAdmin = Annotated[User, Depends(get_super_admin)]


@dataclass(frozen=True)
class TenantContext:
    tenant_id: UUID
    user_id: UUID


def require_tenant(permission: Permission) -> Callable[..., TenantContext]:
    """Resolve {tenant_slug} from the path and check the caller's permission in it."""

    def dependency(
        tenant_slug: str, request: Request, user: CurrentUser, session: DbSession
    ) -> TenantContext:
        tenant = tenants.get_tenant(session, tenant_slug)
        role = tenants.get_role(session, tenant_id=tenant.id, user_id=user.id) if tenant else None

        if tenant and role and permission in ROLE_PERMISSIONS[role]:
            return TenantContext(tenant_id=tenant.id, user_id=user.id)

        if user.is_super_admin and permission in SUPER_ADMIN_PERMISSIONS:
            if tenant is None:
                raise HTTPException(404, "This organization doesn't exist.")
            # Committed now, so access is recorded even if the request fails later.
            tenants.record_audit(
                session,
                actor_user_id=user.id,
                tenant_id=tenant.id,
                action=permission,
                target=f"{request.method} {request.url.path}",
            )
            session.commit()
            return TenantContext(tenant_id=tenant.id, user_id=user.id)

        # Same answer whether or not the tenant exists, so slugs can't be guessed.
        raise HTTPException(403, "You don't have access to this organization.")

    return dependency
