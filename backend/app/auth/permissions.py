"""Which role may do what inside a tenant. Routes ask for a permission, never a role."""

from typing import Literal

Permission = Literal["query:run", "documents:read", "documents:write"]

TENANT_MEMBER: frozenset[Permission] = frozenset({"query:run", "documents:read", "documents:write"})

# org_admin and user are deliberately equal for now. To split them, extend org_admin here.
ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "org_admin": TENANT_MEMBER,
    "user": TENANT_MEMBER,
}

# What a super admin may do in a tenant they don't belong to.
SUPER_ADMIN_PERMISSIONS: frozenset[Permission] = TENANT_MEMBER
