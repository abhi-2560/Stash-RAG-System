"""Initial schema

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = [
    """
    CREATE TABLE tenants (
      id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      name        text NOT NULL,
      slug        text NOT NULL UNIQUE,
      created_at  timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE users (
      id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      clerk_user_id   text NOT NULL UNIQUE,
      email           text NOT NULL,
      is_super_admin  boolean NOT NULL DEFAULT false,
      created_at      timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE memberships (
      tenant_id  uuid NOT NULL REFERENCES tenants(id),
      user_id    uuid NOT NULL REFERENCES users(id),
      role       text NOT NULL CHECK (role IN ('org_admin', 'user')),
      PRIMARY KEY (tenant_id, user_id)
    )
    """,
    """
    CREATE TABLE audit_log (
      id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      actor_user_id  uuid NOT NULL REFERENCES users(id),
      tenant_id      uuid REFERENCES tenants(id),
      action         text NOT NULL,
      target         text,
      created_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE documents (
      id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id     uuid NOT NULL REFERENCES tenants(id),
      uploaded_by   uuid REFERENCES users(id),
      title         text NOT NULL,
      doc_type      text NOT NULL,
      storage_path  text NOT NULL,
      parsed_path   text,
      content_hash  text NOT NULL,
      status        text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
      error         text,
      chunk_count   int NOT NULL DEFAULT 0,
      created_at    timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, id),
      UNIQUE (tenant_id, content_hash)
    )
    """,
    """
    CREATE TABLE index_versions (
      id           int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      tenant_id    uuid NOT NULL REFERENCES tenants(id),
      chunker      text NOT NULL,
      chunk_size   int NOT NULL,
      overlap      int NOT NULL,
      embed_model  text NOT NULL,
      is_active    boolean NOT NULL DEFAULT false,
      created_at   timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, id)
    )
    """,
    "CREATE UNIQUE INDEX one_active_index ON index_versions (tenant_id) WHERE is_active",
    # HNSW indexes are not created here: each index version gets its own partial index
    # (chunks_hnsw_v<id>) when the version is created.
    """
    CREATE TABLE chunks (
      tenant_id         uuid NOT NULL,
      id                bigint GENERATED ALWAYS AS IDENTITY,
      document_id       uuid NOT NULL,
      index_version_id  int NOT NULL,
      content           text NOT NULL,
      char_start        int NOT NULL,
      char_end          int NOT NULL,
      page              int,
      embedding         vector(1024) NOT NULL,
      content_tsv       tsvector
                        GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
      doc_title         text NOT NULL,
      doc_type          text NOT NULL,
      PRIMARY KEY (tenant_id, id),
      FOREIGN KEY (tenant_id, document_id)
        REFERENCES documents (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, index_version_id)
        REFERENCES index_versions (tenant_id, id)
    )
    """,
    "CREATE INDEX chunks_tenant_id_document_id_idx ON chunks (tenant_id, document_id)",
    "CREATE INDEX chunks_content_tsv_idx ON chunks USING gin (content_tsv)",
    """
    CREATE TABLE queries (
      id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id         uuid NOT NULL REFERENCES tenants(id),
      user_id           uuid NOT NULL REFERENCES users(id),
      index_version_id  int,
      question          text NOT NULL,
      answer            text,
      citations         jsonb NOT NULL DEFAULT '[]',
      model             text NOT NULL,
      latency_ms        int,
      tokens_in         int,
      tokens_out        int,
      cost_usd          numeric(10, 6),
      created_at        timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (tenant_id, index_version_id)
        REFERENCES index_versions (tenant_id, id)
    )
    """,
    "CREATE INDEX queries_tenant_id_created_at_idx ON queries (tenant_id, created_at DESC)",
    """
    CREATE TABLE eval_datasets (
      id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id  uuid NOT NULL REFERENCES tenants(id),
      name       text NOT NULL,
      version    int NOT NULL,
      UNIQUE (tenant_id, id),
      UNIQUE (tenant_id, name, version)
    )
    """,
    """
    CREATE TABLE eval_questions (
      id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      dataset_id        uuid NOT NULL REFERENCES eval_datasets(id) ON DELETE CASCADE,
      question          text NOT NULL,
      reference_answer  text,
      category          text NOT NULL,
      evidence          jsonb NOT NULL DEFAULT '[]'
    )
    """,
    """
    CREATE TABLE eval_runs (
      id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id         uuid NOT NULL REFERENCES tenants(id),
      dataset_id        uuid NOT NULL,
      index_version_id  int NOT NULL,
      status            text NOT NULL DEFAULT 'running',
      config            jsonb NOT NULL,
      config_hash       text NOT NULL,
      git_sha           text,
      summary_metrics   jsonb,
      created_at        timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (tenant_id, dataset_id)
        REFERENCES eval_datasets (tenant_id, id),
      FOREIGN KEY (tenant_id, index_version_id)
        REFERENCES index_versions (tenant_id, id)
    )
    """,
    """
    CREATE TABLE eval_results (
      run_id       uuid NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
      question_id  uuid NOT NULL REFERENCES eval_questions(id),
      answer       text,
      retrieved    jsonb NOT NULL,
      scores       jsonb NOT NULL,
      latency_ms   int,
      cost_usd     numeric(10, 6),
      PRIMARY KEY (run_id, question_id)
    )
    """,
    """
    CREATE TABLE llm_cache (
      cache_key   text PRIMARY KEY,
      tenant_id   uuid NOT NULL REFERENCES tenants(id),
      response    jsonb NOT NULL,
      created_at  timestamptz NOT NULL DEFAULT now()
    )
    """,
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for statement in TABLES:
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE llm_cache, eval_results, eval_runs, eval_questions, eval_datasets,
          queries, chunks, index_versions, documents, audit_log, memberships, users, tenants
        """
    )
    op.execute("DROP EXTENSION vector")
