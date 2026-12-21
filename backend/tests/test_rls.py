"""Row-level security: even a query that forgets its tenant filter stays inside its tenant.

These run as the role the app runs as. Most other API tests do too (see conftest)."""

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from conftest import TEST_DB, make_document
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    Chunk,
    Conversation,
    Document,
    IndexVersion,
    Query,
    QueryFeedback,
    UsageEvent,
)
from app.db.session import APP_ROLE, create_app_engine
from app.db.tenancy import scope_to_tenant
from app.documents.indexes import ensure_active_index
from app.providers.vector_store import PgVectorStore

CONTENT = [Document, Chunk, Conversation, Query, QueryFeedback, IndexVersion, UsageEvent]
VECTOR = [0.1] * 1024


@pytest.fixture
def data(session: Session, world) -> SimpleNamespace:
    """One row of every kind of content in tenants a and b."""
    ids = {}
    for tenant, user, document in (
        (world.a, world.member_a, world.doc_a),
        (world.b, world.member_b, world.doc_b),
    ):
        index = ensure_active_index(session, tenant.id)
        chat = Conversation(tenant_id=tenant.id, user_id=user.id, title="t")
        session.add(chat)
        session.flush()
        query = Query(
            tenant_id=tenant.id,
            user_id=user.id,
            conversation_id=chat.id,
            question="?",
            outcome="answered",
            model="m",
        )
        session.add(query)
        session.flush()
        session.add_all(
            [
                QueryFeedback(tenant_id=tenant.id, query_id=query.id, user_id=user.id, rating=1),
                UsageEvent(
                    tenant_id=tenant.id, kind="question", model="m", tokens_in=1, tokens_out=1
                ),
                Chunk(
                    tenant_id=tenant.id,
                    document_id=document.id,
                    index_version_id=index.id,
                    content=f"secret of {tenant.slug}",
                    char_start=0,
                    char_end=11,
                    embedding=VECTOR,
                    doc_title="t",
                    doc_type="md",
                ),
            ]
        )
        ids[tenant.slug] = index.id
    session.commit()
    return SimpleNamespace(world=world, index=ids)


@pytest.fixture
def as_app(session: Session, data) -> Iterator[Session]:
    """The same data, seen by the app's role. No tenant chosen yet."""
    w = data.world  # loaded now: later, the other tenant's rows can't be read
    _ = (w.a.id, w.b.id, w.a.slug, w.b.slug, w.doc_a.id, w.doc_b.id)
    session.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
    yield session
    session.rollback()
    session.info.clear()
    session.execute(text("RESET ROLE"))
    session.execute(text("SELECT set_config('app.tenant_id', '', true)"))


@pytest.mark.parametrize("model", CONTENT, ids=lambda m: m.__tablename__)
def test_without_a_tenant_nothing_is_visible(as_app: Session, model) -> None:
    assert as_app.scalars(select(model.tenant_id)).all() == []


@pytest.mark.parametrize("model", CONTENT, ids=lambda m: m.__tablename__)
def test_a_query_with_no_filter_at_all_sees_one_tenant(as_app: Session, data, model) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    assert set(as_app.scalars(select(model.tenant_id))) == {data.world.a.id}


def test_search_with_the_wrong_tenant_passed_in_finds_nothing(as_app: Session, data) -> None:
    """The bug this exists for: code that searches with somebody else's tenant ID."""
    scope_to_tenant(as_app, data.world.a.id)
    store = PgVectorStore(as_app)
    b = data.world.b.id
    assert (
        store.search(tenant_id=b, index_version_id=data.index["b"], embedding=VECTOR, limit=5) == []
    )
    own = store.search(
        tenant_id=data.world.a.id, index_version_id=data.index["a"], embedding=VECTOR, limit=5
    )
    assert [hit.content for hit in own] == ["secret of a"]


def test_keyword_search_with_the_wrong_tenant_passed_in_finds_nothing(as_app, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    store = PgVectorStore(as_app)
    for tenant, index, found in (
        ("b", data.index["b"], []),
        ("a", data.index["a"], ["secret of a"]),
    ):
        hits = store.keyword_search(
            tenant_id=getattr(data.world, tenant).id,
            index_version_id=index,
            question="secret",
            limit=5,
        )
        assert [hit.content for hit in hits] == found


def test_another_tenants_document_cant_be_fetched_by_id(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    assert as_app.scalar(select(Document).where(Document.id == data.world.doc_b.id)) is None


def test_rows_cant_be_written_into_another_tenant(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    with pytest.raises(DBAPIError, match="row-level security"), as_app.begin_nested():
        as_app.add(make_document(data.world.b, content_hash="planted"))
        as_app.flush()


def test_rows_cant_be_moved_into_another_tenant(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    move = update(Document).values(tenant_id=data.world.b.id, content_hash="moved")
    with pytest.raises(DBAPIError), as_app.begin_nested():
        as_app.execute(move.execution_options(synchronize_session=False))


def test_unfiltered_updates_and_deletes_touch_one_tenant(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    changed = as_app.execute(
        update(Conversation).values(title="changed").returning(Conversation.id)
    )
    assert len(changed.all()) == 1
    deleted = as_app.execute(delete(QueryFeedback).returning(QueryFeedback.tenant_id))
    assert deleted.scalars().all() == [data.world.a.id]
    as_app.execute(text("RESET ROLE"))
    titles = as_app.execute(select(Conversation.tenant_id, Conversation.title)).all()
    assert dict(titles) == {data.world.a.id: "changed", data.world.b.id: "t"}


def test_the_scope_survives_commits(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    as_app.commit()
    assert set(as_app.scalars(select(Document.tenant_id))) == {data.world.a.id}


def test_a_session_cant_change_tenant(as_app: Session, data) -> None:
    scope_to_tenant(as_app, data.world.a.id)
    with pytest.raises(RuntimeError, match="already scoped"):
        scope_to_tenant(as_app, data.world.b.id)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET action = 'nothing happened'",
        "DELETE FROM audit_log",
        "DELETE FROM users",
        "DELETE FROM tenants",
        "UPDATE usage_events SET cost_usd = 0",
        "DELETE FROM usage_events",
        "SELECT * FROM eval_runs",
        "SELECT * FROM llm_cache",
        "DROP TABLE documents",
        "ALTER TABLE documents DISABLE ROW LEVEL SECURITY",
    ],
)
def test_the_app_cant(as_app: Session, statement: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied|must be owner"), as_app.begin_nested():
        as_app.execute(text(statement))


def test_a_new_table_with_tenant_data_needs_a_policy(session: Session) -> None:
    """If this fails for a table you added: give it a policy, as in migration 0006."""
    # These say who belongs where, and are read before any tenant is known.
    access_tables = {"users", "invitations", "audit_log"}
    unprotected = session.scalars(
        text(
            """
            SELECT c.relname FROM pg_class c
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id'
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
              AND has_table_privilege(:role, c.oid, 'SELECT') AND NOT c.relrowsecurity
            """
        ),
        {"role": APP_ROLE},
    ).all()
    assert set(unprotected) == access_tables


def test_the_apps_engine_connects_as_the_restricted_role(engine) -> None:
    url = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    assert TEST_DB in url and get_settings().database_url
    app_engine = create_app_engine(url)
    for _ in range(2):  # also after the connection has been back in the pool
        with app_engine.connect() as connection:
            assert connection.scalar(text("SELECT current_user")) == APP_ROLE
            connection.rollback()
    app_engine.dispose()
