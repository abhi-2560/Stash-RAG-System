"""What each persona may do inside a tenant. Routes ask for a permission, never a persona."""

from typing import Literal

Permission = Literal[
    "query:run",
    "documents:read",
    "documents:write",  # upload, retry, delete
    "members:manage",  # invite people, change personas
    "members:disable",  # disable and re-enable people
    "insights:read",  # everyone's questions, and who asked them
]

# Members use the knowledge base: they ask and read, and change nothing.
MEMBER: frozenset[Permission] = frozenset({"query:run", "documents:read"})
# Org admins also look after its documents and its people.
ORG_ADMIN: frozenset[Permission] = MEMBER | {
    "documents:write",
    "members:manage",
    "members:disable",
    "insights:read",
}

PERSONA_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "org_admin": ORG_ADMIN,
    "org_member": MEMBER,
}

# What the super admin may do in any tenant. Always audited. Never disabling people.
SUPER_ADMIN_PERMISSIONS: frozenset[Permission] = ORG_ADMIN - {"members:disable"}
