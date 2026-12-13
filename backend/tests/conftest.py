from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.orm import Session

from app.config import get_settings, sqlalchemy_url

BACKEND = Path(__file__).parents[1]
TEST_DB = "raglab_test"


def recreate_database(name: str) -> str:
    """Drop and create a database on the DATABASE_URL server. Returns its URL."""
    assert name.startswith(TEST_DB), "refusing to drop a non-test database"
    admin_url = get_settings().database_url
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


def alembic_config(database_url: str) -> Config:
    config = Config(BACKEND / "alembic.ini")
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    url = recreate_database(TEST_DB)
    command.upgrade(alembic_config(url), "head")
    engine = create_engine(sqlalchemy_url(url))
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """A session whose changes, including commits, are rolled back after the test."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()
