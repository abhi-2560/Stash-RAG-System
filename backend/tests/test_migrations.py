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
