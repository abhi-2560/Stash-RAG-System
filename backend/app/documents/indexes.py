"""Index versions: which chunking and embedding settings a tenant's search uses."""

from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import IndexVersion
from app.documents.chunking import CHUNKER
from app.providers.vector_store import PgVectorStore

# Starting values. The eval harness will compare alternatives.
DEFAULTS = {
    "chunker": CHUNKER,
    "chunk_size": 1600,
    "overlap": 200,
    "embed_model": "gemini-embedding-001",
}


def get_active_index(session: Session, tenant_id: UUID) -> IndexVersion | None:
    return session.scalar(
        select(IndexVersion).where(IndexVersion.tenant_id == tenant_id, IndexVersion.is_active)
    )


def ensure_active_index(session: Session, tenant_id: UUID) -> IndexVersion:
    """Create the default index the first time a tenant needs one. Caller commits."""
    # Held until commit, so two jobs can't both create it.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"index:{tenant_id}"))))
    index = get_active_index(session, tenant_id)
    if index is None:
        index = create_index_version(session, tenant_id, is_active=True, **DEFAULTS)
    return index


def create_index_version(
    session: Session,
    tenant_id: UUID,
    *,
    chunker: str,
    chunk_size: int,
    overlap: int,
    embed_model: str,
    is_active: bool = False,
) -> IndexVersion:
    """An empty index version and its vector index. Caller commits."""
    index = IndexVersion(
        tenant_id=tenant_id,
        chunker=chunker,
        chunk_size=chunk_size,
        overlap=overlap,
        embed_model=embed_model,
        is_active=is_active,
    )
    session.add(index)
    session.flush()
    PgVectorStore(session).create_index(index.id)
    return index


def delete_index_versions(session: Session, tenant_id: UUID) -> None:
    """The tenant's chunks, queries, and eval runs must be gone already. Caller commits, soon:
    dropping an index blocks everyone's searches until then."""
    versions = session.scalars(
        delete(IndexVersion).where(IndexVersion.tenant_id == tenant_id).returning(IndexVersion.id)
    ).all()
    for version in versions:
        PgVectorStore(session).drop_index(version)
