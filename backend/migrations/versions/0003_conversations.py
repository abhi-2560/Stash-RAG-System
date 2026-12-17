"""Conversations, so a question can follow on from earlier ones

Questions asked before this each become a conversation of their own.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE conversations (
      id          uuid PRIMARY KEY DEFAULT uuidv7(),
      tenant_id   uuid NOT NULL REFERENCES tenants(id),
      user_id     uuid NOT NULL REFERENCES users(id),
      title       text NOT NULL
                  CONSTRAINT conversations_title_check CHECK (length(title) BETWEEN 1 AND 200),
      created_at  timestamptz NOT NULL DEFAULT now(),
      updated_at  timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, user_id, id)
    )
    """,
    """
    CREATE INDEX conversations_tenant_id_user_id_updated_at_idx
      ON conversations (tenant_id, user_id, updated_at DESC)
    """,
    "ALTER TABLE queries ADD COLUMN conversation_id uuid, ADD COLUMN search_query text",
    "UPDATE queries SET conversation_id = uuidv7()",
    """
    INSERT INTO conversations (id, tenant_id, user_id, title, created_at, updated_at)
      SELECT conversation_id, tenant_id, user_id, coalesce(nullif(left(question, 80), ''), 'Chat'),
             created_at, created_at
      FROM queries
    """,
    "ALTER TABLE queries ALTER COLUMN conversation_id SET NOT NULL",
    # With user_id in the key, a question can't be attached to a colleague's conversation.
    """
    ALTER TABLE queries ADD FOREIGN KEY (tenant_id, user_id, conversation_id)
      REFERENCES conversations (tenant_id, user_id, id)
    """,
    """
    CREATE INDEX queries_tenant_id_conversation_id_created_at_idx
      ON queries (tenant_id, conversation_id, created_at)
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE queries DROP COLUMN conversation_id, DROP COLUMN search_query")
    op.execute("DROP TABLE conversations")
