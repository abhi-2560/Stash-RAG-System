"""FastAPI dependencies. Every route except /health uses one of:

CurrentUser                      signed in, no tenant access implied
SuperAdmin                       platform-wide routes under /admin
require_tenant("<permission>")   anything inside a tenant; the only way to get its ID
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.clerk import (
    ClerkApi,
    ClerkUnavailable,
    InvalidToken,
    TokenVerifier,
    get_clerk_api,
    get_token_verifier,
)
from app.auth.permissions import PERSONA_PERMISSIONS, SUPER_ADMIN_PERMISSIONS, Permission
from app.db.models import User
from app.db.session import get_session
from app.db.tenancy import scope_to_tenant
from app.tenants import service as tenants

DbSession = Annotated[Session, Depends(get_session)]
bearer = HTTPBearer(auto_error=False, description="Clerk session token")


def unauthorized() -> HTTPException:
    return HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})


NO_INVITATION = "You don't have access. Ask your administrator to invite you."
ONLY_ORG_ADMINS = "Only org admins can do this."


def get_current_user(
    session: DbSession,
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
    clerk: Annotated[ClerkApi, Depends(get_clerk_api)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    """Verify the token and return our user row. On first sign-in the row is created from
    the person's invitation; without one they get no row and a 403. Runs on every request,
    so disabling someone takes effect at once."""
    if credentials is None:
        raise unauthorized()
    try:
        clerk_user_id = verifier.verify(credentials.credentials)
        user = tenants.get_user_by_clerk_id(session, clerk_user_id)
        if user is None:
            profile = clerk.profile(clerk_user_id)
            if profile is None:
                raise HTTPException(403, "Verify your email address first.")
            user = tenants.accept_invitation(
                session,
                clerk_user_id=clerk_user_id,
                email=profile.email,
                name=profile.name,
                avatar_url=profile.avatar_url,
            )
            if user is None:
                raise HTTPException(403, NO_INVITATION)
            session.commit()
    except InvalidToken as exc:
        raise unauthorized() from exc
    except ClerkUnavailable as exc:
        raise HTTPException(503, "sign-in service unavailable") from exc

    if user.status == "disabled":
        raise HTTPException(403, "Your account has been disabled.")
    tenants.mark_seen(session, user, datetime.now(UTC))
    if session.dirty:
        session.commit()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_super_admin(user: CurrentUser) -> User:
    if user.persona != "super_admin":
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
        own = tenant is not None and user.tenant_id == tenant.id

        if own:
            if tenant.status == "suspended":
                raise HTTPException(403, "This organization is suspended.")
            if permission not in PERSONA_PERMISSIONS[user.persona]:
                # Safe to say: they already know the organization exists.
                raise HTTPException(403, ONLY_ORG_ADMINS)
            scope_to_tenant(session, tenant.id)
            return TenantContext(tenant_id=tenant.id, user_id=user.id)

        if user.persona == "super_admin" and permission in SUPER_ADMIN_PERMISSIONS:
            if tenant is None:
                raise HTTPException(404, "This organization doesn't exist.")
            # Committed now, so access is recorded even if the request fails later.
            tenants.record_audit(
                session,
                actor_user_id=user.id,
                tenant_id=tenant.id,
                action="tenant.enter",
                target_type="request",
                target_id=f"{request.method} {request.url.path}",
                details={"permission": permission},
            )
            session.commit()
            scope_to_tenant(session, tenant.id)
            return TenantContext(tenant_id=tenant.id, user_id=user.id)

        # Same answer whether or not the tenant exists, so slugs can't be guessed.
        raise HTTPException(403, "You don't have access to this organization.")

    return dependency
