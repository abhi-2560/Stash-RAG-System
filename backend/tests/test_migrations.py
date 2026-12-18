from decimal import Decimal

import pytest
from alembic import command
from conftest import TEST_DB, alembic_config, recreate_database
from sqlalchemy import create_engine, text

from app.config import sqlalchemy_url


@pytest.fixture
def fresh_url() -> str:
    return recreate_database(f"{TEST_DB}_migrations")


def user_objects(url: str) -> list[str]:
    engine = create_engine(sqlalchemy_url(url))
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT relname FROM pg_class
                  WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'S', 'i')
                UNION ALL SELECT proname FROM pg_proc
                  WHERE pronamespace = 'public'::regnamespace
                UNION ALL SELECT typname FROM pg_type
                  WHERE typnamespace = 'public'::regnamespace
                """
            )
        )
        names = sorted(n for n in rows.scalars() if "alembic_version" not in n)
    engine.dispose()
    return names


def test_models_match_migrations(fresh_url: str) -> None:
    config = alembic_config(fresh_url)
    command.upgrade(config, "head")
    command.check(config)  # raises if autogenerate would produce changes


def test_downgrade_removes_everything_and_upgrade_works_again(fresh_url: str) -> None:
    config = alembic_config(fresh_url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    assert user_objects(fresh_url) == []
    command.upgrade(config, "head")


def test_questions_from_before_conversations_each_get_their_own(fresh_url: str) -> None:
    config = alembic_config(fresh_url)
    command.upgrade(config, "0002")
    engine = create_engine(sqlalchemy_url(fresh_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                WITH t AS (INSERT INTO tenants (slug, name) VALUES ('a', 'A') RETURNING id),
                u AS (
                  INSERT INTO users (clerk_user_id, tenant_id, persona, email)
                  SELECT 'user_1', id, 'org_member', 'a@example.com' FROM t
                  RETURNING id, tenant_id
                )
                INSERT INTO queries (tenant_id, user_id, question, outcome, model)
                SELECT tenant_id, id, q, 'answered', 'm'
                FROM u, unnest(ARRAY['How long are backups kept?', 'Who approves leave?']) q
                """
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT q.question, c.title, c.user_id = q.user_id, c.created_at = q.created_at
                FROM queries q JOIN conversations c ON c.id = q.conversation_id
                ORDER BY q.question
                """
            )
        ).all()
    engine.dispose()
    assert rows == [
        ("How long are backups kept?", "How long are backups kept?", True, True),
        ("Who approves leave?", "Who approves leave?", True, True),
    ]


def test_past_use_is_filled_into_the_ledger(fresh_url: str) -> None:
    config = alembic_config(fresh_url)
    command.upgrade(config, "0006")
    engine = create_engine(sqlalchemy_url(fresh_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                WITH t AS (INSERT INTO tenants (slug, name) VALUES ('a', 'A') RETURNING id),
                u AS (
                  INSERT INTO users (clerk_user_id, tenant_id, persona, email)
                  SELECT 'user_1', id, 'org_member', 'a@example.com' FROM t
                  RETURNING id, tenant_id
                ),
                c AS (
                  INSERT INTO conversations (tenant_id, user_id, title)
                  SELECT tenant_id, id, 't' FROM u RETURNING id, tenant_id, user_id
                )
                INSERT INTO queries (tenant_id, user_id, conversation_id, question, outcome,
                                     model, tokens_in, tokens_out)
                SELECT tenant_id, user_id, id, '?', 'answered', 'gemini-3.5-flash-lite',
                       1000000, 100000 FROM c
                """
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT kind, tokens_in, tokens_out, cost_usd, estimated FROM usage_events")
        ).all()
    engine.dispose()
    assert rows == [("question", 1000000, 100000, Decimal("0.55"), False)]
