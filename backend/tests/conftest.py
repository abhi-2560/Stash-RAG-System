import json
import os
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import fake_gemini
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import Engine, create_engine, event, make_url, text
from sqlalchemy.orm import Session

from app.api.query import get_answer_model, get_llm
from app.auth.clerk import (
    ClerkRejected,
    ClerkUnavailable,
    InvalidToken,
    Profile,
    get_clerk_api,
    get_token_verifier,
)
from app.config import ClerkSettings, GeminiSettings, get_settings, sqlalchemy_url
from app.db.models import Document, Tenant, User
from app.db.session import APP_ROLE, get_session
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
        return fake_gemini.embed(text)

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

    def stream_json(self, model, *, system, prompt, schema):
        """The same reply, a few characters at a time."""
        generation = self.generate_json(model, system=system, prompt=prompt, schema=schema)
        raw = json.dumps(generation.data)
        for end in range(7, len(raw) + 7, 7):
            yield raw[:end]
            if self.error:
                raise self.error
        return generation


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


class FakeClerk:
    """Clerk's Backend API. Records invitations instead of sending email. Put an email in
    `refuses` to have Clerk refuse to invite it, or set `down` to make Clerk unreachable."""

    def __init__(self) -> None:
        self.invited: list[dict] = []
        self.revoked: list[str] = []
        self.refuses: set[str] = set()
        self.down = False

    def profile(self, clerk_user_id: str) -> Profile | None:
        if clerk_user_id == "user_deleted":
            raise InvalidToken
        if clerk_user_id == "user_noemail":
            return None
        return Profile(email=f"{clerk_user_id}@example.com", name=clerk_user_id[5:].title())

    def invite(self, email: str, *, redirect_url: str, expires_in_days: int) -> str:
        if self.down:
            raise ClerkUnavailable
        if email in self.refuses:
            raise ClerkRejected("That email address is taken.")
        self.invited.append({"email": email, "redirect_url": redirect_url, "days": expires_in_days})
        return f"inv_{len(self.invited)}"

    def revoke_invitation(self, invitation_id: str) -> None:
        if self.down:
            raise ClerkUnavailable
        self.revoked.append(invitation_id)


@pytest.fixture
def clerk() -> FakeClerk:
    return FakeClerk()


@event.listens_for(Session, "after_begin")
def _keep_test_role(session: Session, transaction, connection) -> None:
    if session.info.get("as_app"):
        connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))


@pytest.fixture
def client(session: Session, storage: LocalStorage, llm: "FakeLLM", clerk: FakeClerk):
    def session_for_request() -> Iterator[Session]:
        """The test's session, as the app's role for the length of one request, so row-level
        security applies to what the route does and not to the test's own setup."""
        session.info["as_app"] = True
        session.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        try:
            yield session
        finally:
            session.rollback()  # as when a real request's session closes
            session.info.clear()
            session.execute(text("RESET ROLE"))
            session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
            session.commit()  # so that a rollback in the test doesn't undo the reset

    app.dependency_overrides = {
        get_session: session_for_request,
        get_token_verifier: FakeVerifier,
        get_clerk_api: lambda: clerk,
        get_storage: lambda: storage,
        get_llm: lambda: llm,
        get_answer_model: lambda: "fake-model",
    }
    yield TestClient(app)
    app.dependency_overrides = {}


def make_document(tenant: Tenant, title: str = "Doc", content_hash: str = "h") -> Document:
    return Document(
        tenant_id=tenant.id,
        title=title,
        original_filename=f"{title}.md",
        doc_type="md",
        size_bytes=1,
        storage_path="x",
        content_hash=content_hash,
    )


@pytest.fixture
def world(session: Session) -> SimpleNamespace:
    """Tenants a and b, each with one document, an org admin, and a member; and the super
    admin ("owner")."""
    a, b = Tenant(slug="a", name="A"), Tenant(slug="b", name="B")
    session.add_all([a, b])
    session.flush()
    users = {
        name: User(
            clerk_user_id=f"user_{name}",
            email=f"{name}@example.com",
            tenant_id=tenant.id if tenant else None,
            persona=persona,
        )
        for name, tenant, persona in (
            ("admin_a", a, "org_admin"),
            ("member_a", a, "org_member"),
            ("admin_b", b, "org_admin"),
            ("member_b", b, "org_member"),
            ("owner", None, "super_admin"),
        )
    }
    docs = {tenant.slug: make_document(tenant, f"Doc {tenant.slug}") for tenant in (a, b)}
    session.add_all([*users.values(), *docs.values()])
    session.commit()
    return SimpleNamespace(a=a, b=b, doc_a=docs["a"], doc_b=docs["b"], **users)


def as_user(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer user_{name}"}
