"""Tables for the whole app. Migrations in migrations/versions are the source of truth;
tests/test_migrations.py fails if these models drift from them."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Every embedding model we try must output this many dimensions.
EMBEDDING_DIMENSIONS = 1024
DOC_TYPES = ("pdf", "docx", "html", "md")


class Base(DeclarativeBase):
    # Same names Postgres generates for unnamed constraints.
    metadata = MetaData(
        naming_convention={
            "pk": "%(table_name)s_pkey",
            "uq": "%(table_name)s_%(column_0_N_name)s_key",
            "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
        }
    )
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[dict[str, Any]]: JSONB,
    }


def uuid_pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=func.uuidv7())


def created_now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def updated_now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now(), onupdate=func.now())


PERSONAS = ("super_admin", "org_admin", "org_member")
ORG_PERSONAS = ("org_admin", "org_member")


def one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


# --- Platform and access ---
# Tenants and users are never deleted: tenants are suspended, users disabled.


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63", name="tenants_slug_check"
        ),
        CheckConstraint("length(name) BETWEEN 1 AND 200", name="tenants_name_check"),
        CheckConstraint(one_of("status", ("active", "suspended")), name="tenants_status_check"),
    )

    id: Mapped[UUID] = uuid_pk()
    slug: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="active")
    # use_alter: tenants and users point at each other.
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", use_alter=True))
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class User(Base):
    """One person, in at most one tenant. Created when they accept an invitation; the super
    admin's row comes from app/seed.py."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(one_of("persona", PERSONAS), name="users_persona_check"),
        # Org users always have a tenant; the super admin never does.
        CheckConstraint(
            "(persona = 'super_admin') = (tenant_id IS NULL)", name="users_tenant_id_check"
        ),
        CheckConstraint(one_of("status", ("active", "disabled")), name="users_status_check"),
        CheckConstraint(
            "(status = 'disabled') = (disabled_at IS NOT NULL)", name="users_disabled_check"
        ),
        CheckConstraint("email = lower(email)", name="users_email_check"),
        CheckConstraint("clerk_user_id LIKE 'user\\_%'", name="users_clerk_user_id_check"),
        Index(
            "one_super_admin",
            "persona",
            unique=True,
            postgresql_where=text("persona = 'super_admin'"),
        ),
        Index(
            "users_tenant_id_persona_idx",
            "tenant_id",
            "persona",
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    clerk_user_id: Mapped[str] = mapped_column(unique=True)
    # Never changes: nobody leaves a tenant.
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id"))
    # Only app/seed.py may write super_admin; no API accepts it.
    persona: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str | None]
    avatar_url: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="active")
    disabled_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    disabled_at: Mapped[datetime | None]
    last_seen_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint(one_of("persona", ORG_PERSONAS), name="invitations_persona_check"),
        CheckConstraint(
            one_of("status", ("pending", "accepted", "revoked", "expired")),
            name="invitations_status_check",
        ),
        CheckConstraint("email = lower(email)", name="invitations_email_check"),
        # Per tenant: if it were unique across tenants, inviting someone would reveal that
        # another organization had invited them.
        Index(
            "invitations_pending_tenant_id_email_key",
            "tenant_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "invitations_pending_email_idx", "email", postgresql_where=text("status = 'pending'")
        ),
        Index("invitations_tenant_id_created_at_idx", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    email: Mapped[str]
    persona: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="pending")
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    clerk_invitation_id: Mapped[str | None]
    expires_at: Mapped[datetime]
    accepted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    accepted_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class AuditLog(Base):
    """Rows are only ever added."""

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("audit_log_tenant_id_created_at_idx", "tenant_id", text("created_at DESC")),
        Index("audit_log_actor_user_id_created_at_idx", "actor_user_id", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id"))
    action: Mapped[str]
    target_type: Mapped[str | None]
    target_id: Mapped[str | None]
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_now()


# --- Documents and search ---


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "content_hash"),
        CheckConstraint(one_of("doc_type", DOC_TYPES), name="documents_doc_type_check"),
        CheckConstraint("size_bytes > 0", name="documents_size_bytes_check"),
        CheckConstraint(
            one_of("status", ("pending", "processing", "ready", "failed")),
            name="documents_status_check",
        ),
        Index("documents_tenant_id_created_at_idx", "tenant_id", text("created_at DESC")),
        Index(
            "documents_unfinished_idx",
            "created_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    # NULL only for documents the eval tooling loads.
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str]
    original_filename: Mapped[str]
    doc_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    content_hash: Mapped[str]
    storage_path: Mapped[str]
    # Extracted text. Chunk and eval-evidence character offsets refer to this file.
    parsed_path: Mapped[str | None]
    page_count: Mapped[int | None]
    status: Mapped[str] = mapped_column(server_default="pending")
    error: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    processing_started_at: Mapped[datetime | None]
    processed_at: Mapped[datetime | None]
    chunk_count: Mapped[int] = mapped_column(server_default=text("0"))
    # Once this document is ready, older ones with the same name and type are deleted.
    replace_older: Mapped[bool] = mapped_column(server_default=text("false"))
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class IndexVersion(Base):
    """One chunking + embedding configuration. Each needs its own partial HNSW index on
    chunks, named chunks_hnsw_v<id>, created when the version is created."""

    __tablename__ = "index_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("chunk_size > 0", name="index_versions_chunk_size_check"),
        CheckConstraint(
            "overlap >= 0 AND overlap < chunk_size", name="index_versions_overlap_check"
        ),
        Index("one_active_index", "tenant_id", unique=True, postgresql_where=text("is_active")),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    chunker: Mapped[str]
    chunk_size: Mapped[int]
    overlap: Mapped[int]
    embed_model: Mapped[str]
    is_active: Mapped[bool] = mapped_column(server_default=text("false"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_now()


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "index_version_id"],
            ["index_versions.tenant_id", "index_versions.id"],
        ),
        CheckConstraint("char_start >= 0 AND char_end > char_start", name="chunks_span_check"),
        Index("chunks_tenant_id_document_id_idx", "tenant_id", "document_id"),
        Index("chunks_content_tsv_idx", "content_tsv", postgresql_using="gin"),
    )

    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    document_id: Mapped[UUID]
    index_version_id: Mapped[int]
    content: Mapped[str]
    char_start: Mapped[int]
    char_end: Mapped[int]
    page: Mapped[int | None]
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    content_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english'::regconfig, content)", persisted=True),
        nullable=True,
    )
    # Copied from documents. Update both in the same transaction.
    doc_title: Mapped[str]
    doc_type: Mapped[str]


class Conversation(Base):
    """One person's chat: questions that can follow on from each other."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "id"),
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="conversations_title_check"),
        Index(
            "conversations_tenant_id_user_id_updated_at_idx",
            "tenant_id",
            "user_id",
            text("updated_at DESC"),
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str]
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class Query(Base):
    __tablename__ = "queries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        # With user_id in the key, a question can't be in a colleague's conversation.
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            ["conversations.tenant_id", "conversations.user_id", "conversations.id"],
        ),
        Index(
            "queries_tenant_id_conversation_id_created_at_idx",
            "tenant_id",
            "conversation_id",
            "created_at",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "index_version_id"],
            ["index_versions.tenant_id", "index_versions.id"],
        ),
        CheckConstraint(
            one_of("outcome", ("answered", "no_answer", "error")), name="queries_outcome_check"
        ),
        Index("queries_tenant_id_created_at_idx", "tenant_id", text("created_at DESC")),
        Index(
            "queries_tenant_id_user_id_created_at_idx",
            "tenant_id",
            "user_id",
            text("created_at DESC"),
        ),
        Index(
            "queries_no_answer_idx",
            "tenant_id",
            text("created_at DESC"),
            postgresql_where=text("outcome = 'no_answer'"),
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    # May be the super admin's.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    conversation_id: Mapped[UUID]
    index_version_id: Mapped[int | None]
    question: Mapped[str]
    # What was searched for, when a follow-up had to be rewritten to make sense on its own.
    search_query: Mapped[str | None]
    answer: Mapped[str | None]
    outcome: Mapped[str]
    error: Mapped[str | None]
    # Snapshot, so old answers stay readable after re-indexing deletes their chunks.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))
    model: Mapped[str]
    latency_ms: Mapped[int | None]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    created_at: Mapped[datetime] = created_now()


class QueryFeedback(Base):
    """One rating per answer, by the person who asked."""

    __tablename__ = "query_feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "query_id"], ["queries.tenant_id", "queries.id"], ondelete="CASCADE"
        ),
        CheckConstraint("rating IN (-1, 1)", name="query_feedback_rating_check"),
        CheckConstraint("length(comment) BETWEEN 1 AND 1000", name="query_feedback_comment_check"),
    )

    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    query_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None]
    created_at: Mapped[datetime] = created_now()
    updated_at: Mapped[datetime] = updated_now()


class UsageEvent(Base):
    """What one question or one document's processing used of one model. Only added to."""

    __tablename__ = "usage_events"
    __table_args__ = (
        CheckConstraint(one_of("kind", ("question", "document")), name="usage_events_kind_check"),
        Index("usage_events_tenant_id_created_at_idx", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    kind: Mapped[str]
    model: Mapped[str]
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    # Counted from the length of the text, where the provider reports nothing.
    estimated: Mapped[bool] = mapped_column(server_default=text("false"))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    created_at: Mapped[datetime] = created_now()


# --- Evals ---


class EvalDataset(Base):
    __tablename__ = "eval_datasets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name", "version"),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str]
    version: Mapped[int]


class EvalQuestion(Base):
    __tablename__ = "eval_questions"

    id: Mapped[UUID] = uuid_pk()
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("eval_datasets.id", ondelete="CASCADE"))
    question: Mapped[str]
    reference_answer: Mapped[str | None]
    category: Mapped[str]
    # [{document_id, char_start, char_end}], never chunk ids: those change with chunking.
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))


class EvalRun(Base):
    __tablename__ = "eval_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "dataset_id"],
            ["eval_datasets.tenant_id", "eval_datasets.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "index_version_id"],
            ["index_versions.tenant_id", "index_versions.id"],
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    dataset_id: Mapped[UUID]
    index_version_id: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="running")
    config: Mapped[dict[str, Any]]
    config_hash: Mapped[str]
    git_sha: Mapped[str | None]
    summary_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_now()


class EvalResult(Base):
    """The primary key lets an interrupted run resume where it stopped."""

    __tablename__ = "eval_results"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="CASCADE"), primary_key=True
    )
    question_id: Mapped[UUID] = mapped_column(ForeignKey("eval_questions.id"), primary_key=True)
    answer: Mapped[str | None]
    retrieved: Mapped[Any] = mapped_column(JSONB)
    scores: Mapped[dict[str, Any]]
    latency_ms: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))


class LlmCache(Base):
    __tablename__ = "llm_cache"

    # Hash of tenant + model + prompt + settings.
    cache_key: Mapped[str] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    response: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = created_now()
