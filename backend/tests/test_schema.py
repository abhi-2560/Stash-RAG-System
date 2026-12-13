"""Rules the database itself must enforce, above all tenant isolation."""

from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    EMBEDDING_DIMENSIONS,
    Chunk,
    Document,
    EvalDataset,
    EvalRun,
    IndexVersion,
    Membership,
    Query,
    Tenant,
    User,
)


def add(session: Session, obj):
    session.add(obj)
    session.flush()
    return obj


def make_tenant(session: Session, slug: str) -> Tenant:
    return add(session, Tenant(name=slug, slug=slug))


def make_user(session: Session) -> User:
    return add(session, User(clerk_user_id="user_1", email="a@example.com"))


def make_document(session: Session, tenant: Tenant, content_hash: str = "h") -> Document:
    return add(
        session,
        Document(
            tenant_id=tenant.id,
            title="Doc",
            doc_type="md",
            storage_path="x",
            content_hash=content_hash,
        ),
    )


def make_index(session: Session, tenant: Tenant, is_active: bool = True) -> IndexVersion:
    return add(
        session,
        IndexVersion(
            tenant_id=tenant.id,
            chunker="c",
            chunk_size=500,
            overlap=50,
            embed_model="m",
            is_active=is_active,
        ),
    )


def make_chunk(tenant_id: UUID, document: Document, index: IndexVersion) -> Chunk:
    return Chunk(
        tenant_id=tenant_id,
        document_id=document.id,
        index_version_id=index.id,
        content="rotating database credentials",
        char_start=0,
        char_end=29,
        embedding=[0.1] * EMBEDDING_DIMENSIONS,
        doc_title="Doc",
        doc_type="md",
    )


def assert_rejected(session: Session, obj, constraint: str) -> None:
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        add(session, obj)
    assert error.value.orig.diag.constraint_name == constraint


def test_chunk_cannot_use_another_tenants_document_or_index(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    doc_a, index_a = make_document(session, a), make_index(session, a)
    doc_b, index_b = make_document(session, b), make_index(session, b)

    add(session, make_chunk(a.id, doc_a, index_a))
    assert_rejected(session, make_chunk(a.id, doc_b, index_a), "chunks_tenant_id_document_id_fkey")
    assert_rejected(
        session, make_chunk(a.id, doc_a, index_b), "chunks_tenant_id_index_version_id_fkey"
    )


def test_query_and_eval_run_cannot_use_another_tenants_records(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    user = make_user(session)
    index_a, index_b = make_index(session, a), make_index(session, b)
    data_a = add(session, EvalDataset(tenant_id=a.id, name="golden", version=1))
    data_b = add(session, EvalDataset(tenant_id=b.id, name="golden", version=1))

    def run(dataset: EvalDataset, index: IndexVersion) -> EvalRun:
        return EvalRun(
            tenant_id=a.id,
            dataset_id=dataset.id,
            index_version_id=index.id,
            config={},
            config_hash="h",
        )

    add(session, run(data_a, index_a))
    assert_rejected(session, run(data_b, index_a), "eval_runs_tenant_id_dataset_id_fkey")
    assert_rejected(session, run(data_a, index_b), "eval_runs_tenant_id_index_version_id_fkey")
    assert_rejected(
        session,
        Query(
            tenant_id=a.id, user_id=user.id, index_version_id=index_b.id, question="?", model="m"
        ),
        "queries_tenant_id_index_version_id_fkey",
    )


def test_duplicate_document_is_rejected_per_tenant_only(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    make_document(session, a, "same")
    make_document(session, b, "same")
    duplicate = Document(
        tenant_id=a.id, title="Doc", doc_type="md", storage_path="x", content_hash="same"
    )
    assert_rejected(session, duplicate, "documents_tenant_id_content_hash_key")


def test_only_one_active_index_per_tenant(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    make_index(session, a)
    make_index(session, a, is_active=False)
    make_index(session, b)
    second = IndexVersion(
        tenant_id=a.id, chunker="c", chunk_size=1, overlap=0, embed_model="m", is_active=True
    )
    assert_rejected(session, second, "one_active_index")


def test_super_admin_is_not_a_membership_role(session: Session) -> None:
    tenant, user = make_tenant(session, "a"), make_user(session)
    assert user.is_super_admin is False
    bad = Membership(tenant_id=tenant.id, user_id=user.id, role="super_admin")
    assert_rejected(session, bad, "memberships_role_check")
    add(session, Membership(tenant_id=tenant.id, user_id=user.id, role="org_admin"))


def test_chunk_is_searchable_and_deleted_with_its_document(session: Session) -> None:
    tenant = make_tenant(session, "a")
    document, index = make_document(session, tenant), make_index(session, tenant)
    add(session, make_chunk(tenant.id, document, index))

    by_keyword = select(Chunk).where(
        Chunk.content_tsv.op("@@")(func.plainto_tsquery("english", "rotate credential"))
    )
    by_vector = select(Chunk).order_by(
        Chunk.embedding.cosine_distance([0.1] * EMBEDDING_DIMENSIONS)
    )
    assert len(session.scalars(by_keyword).all()) == 1
    assert len(session.scalars(by_vector).all()) == 1

    session.delete(document)
    session.flush()
    assert session.scalar(select(func.count()).select_from(Chunk)) == 0
