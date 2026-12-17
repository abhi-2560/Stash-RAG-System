"""Rules the database itself must enforce, above all tenant isolation."""

from uuid import UUID

import pytest
from conftest import make_document as conftest_document
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    EMBEDDING_DIMENSIONS,
    Chunk,
    Conversation,
    Document,
    EvalDataset,
    EvalRun,
    IndexVersion,
    Invitation,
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


def make_user(session: Session, tenant: Tenant, n: int = 1, **values) -> User:
    defaults = {
        "clerk_user_id": f"user_{n}",
        "email": f"u{n}@example.com",
        "tenant_id": tenant.id,
        "persona": "org_member",
    }
    return User(**(defaults | values))


def make_document(session: Session, tenant: Tenant, content_hash: str = "h") -> Document:
    return add(session, conftest_document(tenant, content_hash=content_hash))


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
    user = add(session, make_user(session, a))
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
    chat = add(session, Conversation(tenant_id=a.id, user_id=user.id, title="t"))
    colleague = add(session, make_user(session, a, 2))
    assert_rejected(
        session,
        Query(
            tenant_id=a.id,
            user_id=colleague.id,
            conversation_id=chat.id,
            question="?",
            outcome="answered",
            model="m",
        ),
        "queries_tenant_id_user_id_conversation_id_fkey",
    )
    assert_rejected(
        session,
        Query(
            tenant_id=a.id,
            user_id=user.id,
            conversation_id=chat.id,
            index_version_id=index_b.id,
            question="?",
            outcome="answered",
            model="m",
        ),
        "queries_tenant_id_index_version_id_fkey",
    )


def test_duplicate_document_is_rejected_per_tenant_only(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    make_document(session, a, "same")
    make_document(session, b, "same")
    duplicate = conftest_document(a, content_hash="same")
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


def test_persona_and_tenant_go_together(session: Session) -> None:
    tenant = make_tenant(session, "a")
    assert_rejected(
        session, make_user(session, tenant, persona="super_admin"), "users_tenant_id_check"
    )
    assert_rejected(session, make_user(session, tenant, tenant_id=None), "users_tenant_id_check")
    assert_rejected(session, make_user(session, tenant, persona="user"), "users_persona_check")
    user = add(session, make_user(session, tenant))
    assert (user.status, user.disabled_at) == ("active", None)


def test_there_is_at_most_one_super_admin(session: Session) -> None:
    tenant = make_tenant(session, "a")
    add(session, make_user(session, tenant, 1, persona="super_admin", tenant_id=None))
    second = make_user(session, tenant, 2, persona="super_admin", tenant_id=None)
    assert_rejected(session, second, "one_super_admin")


def test_user_rows_are_checked(session: Session) -> None:
    tenant = make_tenant(session, "a")
    add(session, make_user(session, tenant, 1))
    assert_rejected(
        session, make_user(session, tenant, 2, email="u1@example.com"), "users_email_key"
    )
    assert_rejected(
        session, make_user(session, tenant, 2, email="U2@example.com"), "users_email_check"
    )
    assert_rejected(
        session, make_user(session, tenant, 2, status="disabled"), "users_disabled_check"
    )
    bad_id = make_user(session, tenant, 2, clerk_user_id="userx2")
    assert_rejected(session, bad_id, "users_clerk_user_id_check")


def test_one_pending_invitation_per_email_and_tenant(session: Session) -> None:
    a, b = make_tenant(session, "a"), make_tenant(session, "b")
    inviter = add(session, make_user(session, a))

    def invitation(tenant: Tenant, status: str = "pending") -> Invitation:
        return Invitation(
            tenant_id=tenant.id,
            email="x@example.com",
            persona="org_member",
            status=status,
            invited_by=inviter.id,
            expires_at=func.now(),
        )

    add(session, invitation(a, "revoked"))
    add(session, invitation(a))
    add(session, invitation(b))
    assert_rejected(session, invitation(a), "invitations_pending_tenant_id_email_key")


def test_tenants_have_no_deleted_status(session: Session) -> None:
    assert_rejected(session, Tenant(slug="x", name="X", status="deleted"), "tenants_status_check")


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
