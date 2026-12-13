"""Procrastinate 3.12.0 job queue schema

Uses a copy of the SQL instead of the installed package's, so this migration always
produces the same result. When upgrading Procrastinate, add a migration that runs the
files from its sql/migrations directory.

Revision ID: 0002
Revises: 0001
"""

from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SCHEMA = Path(__file__).parents[1] / "sql" / "procrastinate_3.12.0.sql"


def upgrade() -> None:
    # The raw cursor runs the multi-statement script without parsing ":" or "%".
    with op.get_bind().connection.cursor() as cursor:
        cursor.execute(SCHEMA.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute(
        r"""
        DO $$
        DECLARE item record;
        BEGIN
          FOR item IN SELECT tablename FROM pg_tables
            WHERE schemaname = current_schema() AND tablename LIKE 'procrastinate\_%'
          LOOP EXECUTE format('DROP TABLE %I CASCADE', item.tablename); END LOOP;

          FOR item IN SELECT oid::regprocedure AS signature FROM pg_proc
            WHERE pronamespace = current_schema()::regnamespace
              AND proname LIKE 'procrastinate\_%'
          LOOP EXECUTE format('DROP FUNCTION %s CASCADE', item.signature); END LOOP;

          FOR item IN SELECT typname FROM pg_type
            WHERE typnamespace = current_schema()::regnamespace
              AND typname LIKE 'procrastinate\_%' AND typtype IN ('e', 'c')
          LOOP EXECUTE format('DROP TYPE %I CASCADE', item.typname); END LOOP;
        END $$
        """
    )
