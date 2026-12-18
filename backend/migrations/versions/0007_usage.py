"""A ledger of what each tenant's use of the model cost

Earlier use is filled in as far as it can be known: questions from their recorded tokens,
and the processing of documents that still exist from the length of their text.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

ROLE = "raglab_app"
CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"

# List prices in USD per million tokens (input, output) when this was written, for the past
# only. New rows are priced by the app, from its settings.
PRICES = """(VALUES ('gemini-3.5-flash-lite', 0.30, 2.50), ('gemini-embedding-001', 0.15, 0.0))
    AS price(model, per_in, per_out)"""


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE usage_events (
          id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          tenant_id   uuid NOT NULL REFERENCES tenants(id),
          kind        text NOT NULL
                      CONSTRAINT usage_events_kind_check CHECK (kind IN ('question', 'document')),
          model       text NOT NULL,
          tokens_in   int NOT NULL,
          tokens_out  int NOT NULL,
          estimated   boolean NOT NULL DEFAULT false,
          cost_usd    numeric(12, 8),
          created_at  timestamptz NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE INDEX usage_events_tenant_id_created_at_idx
          ON usage_events (tenant_id, created_at)
        """,
        # Added to, never changed.
        f"GRANT SELECT, INSERT ON usage_events TO {ROLE}",
        "ALTER TABLE usage_events ENABLE ROW LEVEL SECURITY",
        f"CREATE POLICY tenant_isolation ON usage_events USING (tenant_id = {CURRENT_TENANT})",
        f"""
        INSERT INTO usage_events
          (tenant_id, kind, model, tokens_in, tokens_out, cost_usd, created_at)
        SELECT q.tenant_id, 'question', q.model, q.tokens_in, coalesce(q.tokens_out, 0),
               (q.tokens_in * price.per_in + coalesce(q.tokens_out, 0) * price.per_out) / 1e6,
               q.created_at
        FROM queries q LEFT JOIN {PRICES} ON price.model = q.model
        WHERE q.tokens_in > 0
        """,
        # uploaded_by is NULL for what the evals loaded: that didn't go through the app.
        f"""
        INSERT INTO usage_events
          (tenant_id, kind, model, tokens_in, tokens_out, estimated, cost_usd, created_at)
        SELECT d.tenant_id, 'document', v.embed_model,
               round(sum(length(c.content)) / 4.2), 0, true,
               round(sum(length(c.content)) / 4.2) * max(price.per_in) / 1e6,
               coalesce(d.processed_at, d.created_at)
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        JOIN index_versions v ON v.id = c.index_version_id
        LEFT JOIN {PRICES} ON price.model = v.embed_model
        WHERE d.uploaded_by IS NOT NULL
        GROUP BY d.id, v.id
        """,
        # The super admin's report reads across tenants. It returns counts and no content.
        """
        CREATE FUNCTION usage_by_tenant(start timestamptz, stop timestamptz)
        RETURNS TABLE (
          tenant_id uuid, slug text, name text, status text,
          people bigint, documents bigint, storage_bytes bigint,
          questions bigint, tokens_in bigint, tokens_out bigint,
          cost_usd numeric, unpriced boolean
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
          SELECT t.id, t.slug, t.name, t.status,
            (SELECT count(*) FROM users u WHERE u.tenant_id = t.id AND u.status = 'active'),
            (SELECT count(*) FROM documents d WHERE d.tenant_id = t.id),
            (SELECT coalesce(sum(size_bytes), 0)::bigint FROM documents d
               WHERE d.tenant_id = t.id),
            (SELECT count(*) FROM queries q WHERE q.tenant_id = t.id
               AND q.created_at >= start AND q.created_at < stop),
            coalesce(sum(e.tokens_in), 0)::bigint,
            coalesce(sum(e.tokens_out), 0)::bigint,
            coalesce(sum(e.cost_usd), 0),
            coalesce(bool_or(e.id IS NOT NULL AND e.cost_usd IS NULL), false)
          FROM tenants t
          LEFT JOIN usage_events e
            ON e.tenant_id = t.id AND e.created_at >= start AND e.created_at < stop
          GROUP BY t.id
          ORDER BY coalesce(sum(e.cost_usd), 0) DESC, t.name, t.id
        $$
        """,
        "REVOKE ALL ON FUNCTION usage_by_tenant(timestamptz, timestamptz) FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION usage_by_tenant(timestamptz, timestamptz) TO {ROLE}",
    ]
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP FUNCTION usage_by_tenant(timestamptz, timestamptz)")
    op.execute("DROP TABLE usage_events")
