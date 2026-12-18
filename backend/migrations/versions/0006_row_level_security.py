"""Row-level security: Postgres itself keeps tenants out of each other's content

The API and the worker switch to the role raglab_app (see app/db/session.py), which sees only
the rows of the tenant named in the app.tenant_id setting, and none at all without it.
Migrations, the seed script and the evals keep running as the owner, which policies don't
apply to.

A new table with tenant content needs a grant and a policy here; tests/test_rls.py fails
until it has both.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

ROLE = "raglab_app"
CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"

# Everything a tenant owns that the app reads or writes.
PROTECTED = [
    "documents",
    "chunks",
    "conversations",
    "queries",
    "query_feedback",
    "index_versions",
]


def upgrade() -> None:
    statements = [
        # Roles belong to the whole server, so it may exist already, from another database.
        f"""
        DO $$ BEGIN
          CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
        """,
        f"""
        DO $$ BEGIN
          IF NOT pg_has_role(current_user, '{ROLE}', 'SET') THEN
            EXECUTE format('GRANT {ROLE} TO %I', current_user);
          END IF;
        END $$
        """,
        f"GRANT USAGE ON SCHEMA public TO {ROLE}",
        # Needed to find out who is asking, before any tenant is known.
        f"GRANT SELECT, INSERT, UPDATE ON tenants, users, invitations TO {ROLE}",
        f"GRANT SELECT, INSERT ON audit_log TO {ROLE}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(PROTECTED)} TO {ROLE}",
        # The job queue: uploads add jobs in the same transaction as the document.
        f"""
        DO $$
        DECLARE item record;
        BEGIN
          FOR item IN SELECT c.relname, c.relkind FROM pg_class c
            WHERE c.relnamespace = current_schema()::regnamespace
              AND c.relkind IN ('r', 'S') AND c.relname LIKE 'procrastinate\\_%'
          LOOP
            IF item.relkind = 'S' THEN
              EXECUTE format('GRANT USAGE, SELECT ON SEQUENCE %I TO {ROLE}', item.relname);
            ELSE
              EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO {ROLE}', item.relname);
            END IF;
          END LOOP;
        END $$
        """,
        # Only a table's owner may create an index on it, and a tenant's first upload needs one.
        """
        CREATE FUNCTION create_chunk_index(version int) RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
          EXECUTE format(
            'CREATE INDEX %I ON chunks USING hnsw (embedding vector_cosine_ops) '
            'WHERE index_version_id = %s',
            'chunks_hnsw_v' || version, version
          );
        END $$
        """,
        # The super admin's dashboard shows one number across all tenants.
        """
        CREATE FUNCTION platform_document_count() RETURNS bigint
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS 'SELECT count(*) FROM documents'
        """,
        "REVOKE ALL ON FUNCTION create_chunk_index(int), platform_document_count() FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION create_chunk_index(int), platform_document_count() TO {ROLE}",
    ]
    for table in PROTECTED:
        statements += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"CREATE POLICY tenant_isolation ON {table} USING (tenant_id = {CURRENT_TENANT})",
        ]
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    for table in PROTECTED:
        op.execute(f"DROP POLICY tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION create_chunk_index(int), platform_document_count()")
    # Takes back every grant in this database. The role stays: other databases may use it.
    op.execute(f"DROP OWNED BY {ROLE}")
