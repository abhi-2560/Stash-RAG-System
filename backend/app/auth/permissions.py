"""What each persona may do inside a tenant. Routes ask for a permission, never a persona."""

from typing import Literal

Permission = Literal[
    "query:run",
    "documents:read",
    "documents:write",
    "members:manage",  # invite people, change personas
    "members:disable",  # disable and re-enable people
]

# Members and org admins can still both change documents. docs/user-journeys.md makes
# members read-only; that split comes next.
TENANT_MEMBER: frozenset[Permission] = frozenset({"query:run", "documents:read", "documents:write"})

PERSONA_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "org_admin": TENANT_MEMBER | {"members:manage", "members:disable"},
    "org_member": TENANT_MEMBER,
}

# What the super admin may do in any tenant. Always audited. Never disabling people.
SUPER_ADMIN_PERMISSIONS: frozenset[Permission] = TENANT_MEMBER | {"members:manage"}
