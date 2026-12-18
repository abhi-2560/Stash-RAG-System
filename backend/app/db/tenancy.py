"""Tells Postgres which tenant a session is working for. Its row-level security policies
show the app that tenant's rows and no others, whatever a query asks for."""

from uuid import UUID

from sqlalchemy import Connection, event, text
from sqlalchemy.orm import Session, SessionTransaction


def scope_to_tenant(session: Session, tenant_id: UUID) -> None:
    """For the rest of this session, across its commits. A session serves one tenant."""
    current = session.info.setdefault("tenant_id", tenant_id)
    if current != tenant_id:
        raise RuntimeError("this session is already scoped to another tenant")
    _apply(session.connection(), tenant_id)


def _apply(connection: Connection, tenant_id: UUID) -> None:
    # true: for this transaction only, so it can't stay behind on a pooled connection.
    connection.execute(
        text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant_id)}
    )


@event.listens_for(Session, "after_begin")
def _scope_new_transaction(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    if tenant_id := session.info.get("tenant_id"):
        _apply(connection, tenant_id)
