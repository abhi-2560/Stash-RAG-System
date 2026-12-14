import hashlib
import math
import os
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.orm import Session

from app.api.query import get_answer_model, get_llm
from app.auth.clerk import ClerkUnavailable, InvalidToken, get_clerk_users, get_token_verifier
from app.config import ClerkSettings, GeminiSettings, get_settings, sqlalchemy_url
from app.db.models import EMBEDDING_DIMENSIONS, Document, Membership, Tenant, User
from app.db.session import get_session
from app.main import app
from app.providers.llm import Generation
from app.providers.storage import LocalStorage, get_storage

# Tests never see real API keys, whether from .env or the shell. Otherwise a test that needs
# one passes on a developer's machine and fails in CI, or calls a real service.
for settings in (ClerkSettings, GeminiSettings):
    settings.model_config["env_file"] = None
for name in ("CLERK_SECRET_KEY", "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "GEMINI_API_KEY"):
    os.environ.pop(name, None)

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


class FakeLLM:
    """Embeddings count words, so texts sharing words are close, as with a real model.
    Set reply (or error) to choose what generate_json does."""

    def __init__(self) -> None:
        self.reply: dict = {"answerable": True, "answer": "Yes [S1]"}
        self.next_replies: list[dict] = []  # used up first
        self.error: Exception | None = None
        self.prompts: list[str] = []
        self.embedded: list[str] = []

    def _embed(self, text: str) -> list[float]:
        if self.error:
            raise self.error
        vector = [0.001] * EMBEDDING_DIMENSIONS
        for word in re.findall(r"\w+", text.lower()):
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4]) % EMBEDDING_DIMENSIONS] += 1
        length = math.sqrt(sum(x * x for x in vector))
        return [x / length for x in vector]

    def embed_documents(self, model, texts, *, title):
        self.embedded += texts
        return [self._embed(text) for text in texts]

    def embed_query(self, model, text):
        return self._embed(text)

    def generate_json(self, model, *, system, prompt, schema):
        if self.error:
            raise self.error
        self.prompts.append(prompt)
        reply = self.next_replies.pop(0) if self.next_replies else self.reply
        return Generation(data=reply, tokens_in=100, tokens_out=10, seconds=1)


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


class FakeVerifier:
    """The token is the Clerk user ID. Real token checks are covered in test_clerk.py."""

    def verify(self, token: str) -> str:
        if token == "clerk-down":
            raise ClerkUnavailable
        if not token.startswith("user_"):
            raise InvalidToken
        return token


class FakeClerkUsers:
    def primary_email(self, clerk_user_id: str) -> str | None:
        if clerk_user_id == "user_deleted":
            raise InvalidToken
        return None if clerk_user_id == "user_noemail" else f"{clerk_user_id}@example.com"


@pytest.fixture
def client(session: Session, storage: LocalStorage, llm: "FakeLLM"):
    app.dependency_overrides = {
        get_session: lambda: session,
        get_token_verifier: FakeVerifier,
        get_clerk_users: FakeClerkUsers,
        get_storage: lambda: storage,
        get_llm: lambda: llm,
        get_answer_model: lambda: "fake-model",
    }
    yield TestClient(app)
    app.dependency_overrides = {}


@pytest.fixture
def world(session: Session) -> SimpleNamespace:
    """Tenants a and b, each with one document, plus users with different access."""
    a, b = Tenant(slug="a", name="A"), Tenant(slug="b", name="B")
    users = {
        name: User(clerk_user_id=f"user_{name}", email=f"{name}@example.com")
        for name in ("admin_a", "member_a", "member_b", "outsider", "owner")
    }
    users["owner"].is_super_admin = True
    session.add_all([a, b, *users.values()])
    session.flush()
    session.add_all(
        [
            Membership(tenant_id=a.id, user_id=users["admin_a"].id, role="org_admin"),
            Membership(tenant_id=a.id, user_id=users["member_a"].id, role="user"),
            Membership(tenant_id=b.id, user_id=users["member_b"].id, role="user"),
        ]
    )
    docs = {
        tenant.slug: Document(
            tenant_id=tenant.id,
            title=f"Doc {tenant.slug}",
            doc_type="md",
            storage_path="x",
            content_hash="h",
        )
        for tenant in (a, b)
    }
    session.add_all(docs.values())
    session.commit()
    return SimpleNamespace(a=a, b=b, doc_a=docs["a"], doc_b=docs["b"], **users)


def as_user(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer user_{name}"}
