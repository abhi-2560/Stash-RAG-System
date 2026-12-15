"""Baseline schema: see docs/db-schema.md

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = [
    # --- Platform and access. Tenants and users are never deleted. ---
    """
    CREATE TABLE tenants (
      id          uuid PRIMARY KEY DEFAULT uuidv7(),
      slug        text NOT NULL UNIQUE
                  CONSTRAINT tenants_slug_check
                  CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63),
      name        text NOT NULL
                  CONSTRAINT tenants_name_check CHECK (length(name) BETWEEN 1 AND 200),
      status      text NOT NULL DEFAULT 'active'
                  CONSTRAINT tenants_status_check CHECK (status IN ('active', 'suspended')),
      created_by  uuid,
      created_at  timestamptz NOT NULL DEFAULT now(),
      updated_at  timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE users (
      id             uuid PRIMARY KEY DEFAULT uuidv7(),
      clerk_user_id  text NOT NULL UNIQUE
                     CONSTRAINT users_clerk_user_id_check CHECK (clerk_user_id LIKE 'user\\_%'),
      tenant_id      uuid REFERENCES tenants(id),
      persona        text NOT NULL
                     CONSTRAINT users_persona_check
                     CHECK (persona IN ('super_admin', 'org_admin', 'org_member')),
      email          text NOT NULL UNIQUE
                     CONSTRAINT users_email_check CHECK (email = lower(email)),
      name           text,
      avatar_url     text,
      status         text NOT NULL DEFAULT 'active'
                     CONSTRAINT users_status_check CHECK (status IN ('active', 'disabled')),
      disabled_by    uuid REFERENCES users(id),
      disabled_at    timestamptz,
      last_seen_at   timestamptz,
      created_at     timestamptz NOT NULL DEFAULT now(),
      updated_at     timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT users_tenant_id_check CHECK ((persona = 'super_admin') = (tenant_id IS NULL)),
      CONSTRAINT users_disabled_check CHECK ((status = 'disabled') = (disabled_at IS NOT NULL))
    )
    """,
    "ALTER TABLE tenants ADD FOREIGN KEY (created_by) REFERENCES users(id)",
    "CREATE UNIQUE INDEX one_super_admin ON users (persona) WHERE persona = 'super_admin'",
    """
    CREATE INDEX users_tenant_id_persona_idx ON users (tenant_id, persona)
      WHERE status = 'active'
    """,
    """
    CREATE TABLE invitations (
      id                   uuid PRIMARY KEY DEFAULT uuidv7(),
      tenant_id            uuid NOT NULL REFERENCES tenants(id),
      email                text NOT NULL
                           CONSTRAINT invitations_email_check CHECK (email = lower(email)),
      persona              text NOT NULL
                           CONSTRAINT invitations_persona_check
                           CHECK (persona IN ('org_admin', 'org_member')),
      status               text NOT NULL DEFAULT 'pending'
                           CONSTRAINT invitations_status_check
                           CHECK (status IN ('pending', 'accepted', 'revoked', 'expired')),
      invited_by           uuid NOT NULL REFERENCES users(id),
      clerk_invitation_id  text,
      expires_at           timestamptz NOT NULL,
      accepted_by          uuid REFERENCES users(id),
      accepted_at          timestamptz,
      revoked_at           timestamptz,
      created_at           timestamptz NOT NULL DEFAULT now(),
      updated_at           timestamptz NOT NULL DEFAULT now()
    )
    """,
    # One open invitation per person; global, because a person joins only one tenant.
    """
    CREATE UNIQUE INDEX invitations_pending_email_key ON invitations (email)
      WHERE status = 'pending'
    """,
    """
    CREATE INDEX invitations_tenant_id_created_at_idx
      ON invitations (tenant_id, created_at DESC)
    """,
    """
    CREATE TABLE audit_log (
      id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      actor_user_id  uuid NOT NULL REFERENCES users(id),
      tenant_id      uuid REFERENCES tenants(id),
      action         text NOT NULL,
      target_type    text,
      target_id      text,
      details        jsonb,
      created_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX audit_log_tenant_id_created_at_idx ON audit_log (tenant_id, created_at DESC)",
    """
    CREATE INDEX audit_log_actor_user_id_created_at_idx
      ON audit_log (actor_user_id, created_at DESC)
    """,
    # --- Documents and search ---
    """
    CREATE TABLE documents (
      id                     uuid PRIMARY KEY DEFAULT uuidv7(),
      tenant_id              uuid NOT NULL REFERENCES tenants(id),
      uploaded_by            uuid REFERENCES users(id),
      title                  text NOT NULL,
      original_filename      text NOT NULL,
      doc_type               text NOT NULL
                             CONSTRAINT documents_doc_type_check
                             CHECK (doc_type IN ('pdf', 'docx', 'html', 'md')),
      size_bytes             bigint NOT NULL
                             CONSTRAINT documents_size_bytes_check CHECK (size_bytes > 0),
      content_hash           text NOT NULL,
      storage_path           text NOT NULL,
      parsed_path            text,
      page_count             int,
      status                 text NOT NULL DEFAULT 'pending'
                             CONSTRAINT documents_status_check
                             CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
      error                  text,
      attempts               int NOT NULL DEFAULT 0,
      processing_started_at  timestamptz,
      processed_at           timestamptz,
      chunk_count            int NOT NULL DEFAULT 0,
      replace_older          boolean NOT NULL DEFAULT false,
      metadata               jsonb NOT NULL DEFAULT '{}',
      created_at             timestamptz NOT NULL DEFAULT now(),
      updated_at             timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, id),
      UNIQUE (tenant_id, content_hash)
    )
    """,
    "CREATE INDEX documents_tenant_id_created_at_idx ON documents (tenant_id, created_at DESC)",
    """
    CREATE INDEX documents_unfinished_idx ON documents (created_at)
      WHERE status IN ('pending', 'processing')
    """,
    """
    CREATE TABLE index_versions (
      id           int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      tenant_id    uuid NOT NULL REFERENCES tenants(id),
      chunker      text NOT NULL,
      chunk_size   int NOT NULL
                   CONSTRAINT index_versions_chunk_size_check CHECK (chunk_size > 0),
      overlap      int NOT NULL,
      embed_model  text NOT NULL,
      is_active    boolean NOT NULL DEFAULT false,
      created_by   uuid REFERENCES users(id),
      created_at   timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, id),
      CONSTRAINT index_versions_overlap_check CHECK (overlap >= 0 AND overlap < chunk_size)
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
        REFERENCES index_versions (tenant_id, id),
      CONSTRAINT chunks_span_check CHECK (char_start >= 0 AND char_end > char_start)
    )
    """,
    "CREATE INDEX chunks_tenant_id_document_id_idx ON chunks (tenant_id, document_id)",
    "CREATE INDEX chunks_content_tsv_idx ON chunks USING gin (content_tsv)",
    # --- Usage ---
    """
    CREATE TABLE queries (
      id                uuid PRIMARY KEY DEFAULT uuidv7(),
      tenant_id         uuid NOT NULL REFERENCES tenants(id),
      user_id           uuid NOT NULL REFERENCES users(id),
      index_version_id  int,
      question          text NOT NULL,
      answer            text,
      outcome           text NOT NULL
                        CONSTRAINT queries_outcome_check
                        CHECK (outcome IN ('answered', 'no_answer', 'error')),
      error             text,
      citations         jsonb NOT NULL DEFAULT '[]',
      model             text NOT NULL,
      latency_ms        int,
      tokens_in         int,
      tokens_out        int,
      cost_usd          numeric(10, 6),
      created_at        timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, id),
      FOREIGN KEY (tenant_id, index_version_id)
        REFERENCES index_versions (tenant_id, id)
    )
    """,
    "CREATE INDEX queries_tenant_id_created_at_idx ON queries (tenant_id, created_at DESC)",
    """
    CREATE INDEX queries_tenant_id_user_id_created_at_idx
      ON queries (tenant_id, user_id, created_at DESC)
    """,
    """
    CREATE INDEX queries_no_answer_idx ON queries (tenant_id, created_at DESC)
      WHERE outcome = 'no_answer'
    """,
    # --- Evals (super admin only) ---
    """
    CREATE TABLE eval_datasets (
      id         uuid PRIMARY KEY DEFAULT uuidv7(),
      tenant_id  uuid NOT NULL REFERENCES tenants(id),
      name       text NOT NULL,
      version    int NOT NULL,
      UNIQUE (tenant_id, id),
      UNIQUE (tenant_id, name, version)
    )
    """,
    """
    CREATE TABLE eval_questions (
      id                uuid PRIMARY KEY DEFAULT uuidv7(),
      dataset_id        uuid NOT NULL REFERENCES eval_datasets(id) ON DELETE CASCADE,
      question          text NOT NULL,
      reference_answer  text,
      category          text NOT NULL,
      evidence          jsonb NOT NULL DEFAULT '[]'
    )
    """,
    """
    CREATE TABLE eval_runs (
      id                uuid PRIMARY KEY DEFAULT uuidv7(),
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
          queries, chunks, index_versions, documents, audit_log, invitations, users, tenants
        """
    )
    op.execute("DROP EXTENSION vector")
