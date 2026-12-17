from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from app.config import get_settings, sqlalchemy_url

# What the API and the worker run as. Row-level security applies to it; it does not apply to
# superusers or to the owner of the tables, which is what DATABASE_URL logs in as.
APP_ROLE = "raglab_app"


def create_app_engine(database_url: str) -> Engine:
    engine = create_engine(
        sqlalchemy_url(database_url),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )

    @event.listens_for(engine, "connect")
    def _drop_privileges(connection: Any, _record: Any) -> None:
        connection.execute(f"SET ROLE {APP_ROLE}")
        connection.commit()  # otherwise the first rollback would undo it

    return engine


@lru_cache
def get_engine() -> Engine:
    """For the API and the worker. Sees a tenant's content only after scope_to_tenant()."""
    return create_app_engine(get_settings().database_url)


@lru_cache
def get_owner_engine() -> Engine:
    """Sees everything. For commands an operator runs: the seed script and the evals. Never
    for anything that serves a request."""
    return create_engine(
        sqlalchemy_url(get_settings().database_url),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )


def get_session() -> Iterator[Session]:
    """FastAPI dependency. Callers commit; anything uncommitted is rolled back."""
    with Session(get_engine()) as session:
        yield session
