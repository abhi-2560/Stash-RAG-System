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
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Every embedding model we try must output this many dimensions.
EMBEDDING_DIMENSIONS = 1024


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
    return mapped_column(primary_key=True, server_default=func.gen_random_uuid())


def created_now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


# --- Platform and access ---


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = uuid_pk()
    name: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = created_now()


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = uuid_pk()
    clerk_user_id: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str]
    # Platform-wide flag. Only app/seed.py may set it; never expose it through the API.
    is_super_admin: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = created_now()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('org_admin', 'user')", name="memberships_role_check"),
    )

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str]


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id"))
    action: Mapped[str]
    target: Mapped[str | None]
    created_at: Mapped[datetime] = created_now()


# --- Documents and search ---


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "content_hash"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')",
            name="documents_status_check",
        ),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str]
    doc_type: Mapped[str]
    storage_path: Mapped[str]
    # Extracted text. Chunk and eval-evidence character offsets refer to this file.
    parsed_path: Mapped[str | None]
    content_hash: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="pending")
    error: Mapped[str | None]
    chunk_count: Mapped[int] = mapped_column(server_default=text("0"))
    # Once this document is ready, older ones with the same name and type are deleted.
    replace_older: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = created_now()


class IndexVersion(Base):
    """One chunking + embedding configuration. Each needs its own partial HNSW index on
    chunks, named chunks_hnsw_v<id>, created when the version is created."""

    __tablename__ = "index_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        Index("one_active_index", "tenant_id", unique=True, postgresql_where=text("is_active")),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    chunker: Mapped[str]
    chunk_size: Mapped[int]
    overlap: Mapped[int]
    embed_model: Mapped[str]
    is_active: Mapped[bool] = mapped_column(server_default=text("false"))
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


class Query(Base):
    __tablename__ = "queries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "index_version_id"],
            ["index_versions.tenant_id", "index_versions.id"],
        ),
        Index("queries_tenant_id_created_at_idx", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[UUID] = uuid_pk()
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    index_version_id: Mapped[int | None]
    question: Mapped[str]
    answer: Mapped[str | None]
    # Snapshot, so old answers stay readable after re-indexing deletes their chunks.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))
    model: Mapped[str]
    latency_ms: Mapped[int | None]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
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
