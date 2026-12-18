"""Open invitations are unique within a tenant, not across the platform

With one open invitation per email platform-wide, inviting someone told an org admin whether
another organization had invited them.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX invitations_pending_email_key")
    op.execute(
        """
        CREATE UNIQUE INDEX invitations_pending_tenant_id_email_key
          ON invitations (tenant_id, email) WHERE status = 'pending'
        """
    )
    op.execute(
        "CREATE INDEX invitations_pending_email_idx ON invitations (email) WHERE status = 'pending'"
    )


def downgrade() -> None:
    # The old rule allows one per email: keep the oldest.
    op.execute(
        """
        UPDATE invitations i SET status = 'revoked', revoked_at = now()
        WHERE i.status = 'pending' AND EXISTS (
          SELECT 1 FROM invitations older
          WHERE older.status = 'pending' AND older.email = i.email
            AND (older.created_at, older.id) < (i.created_at, i.id)
        )
        """
    )
    op.execute("DROP INDEX invitations_pending_tenant_id_email_key")
    op.execute("DROP INDEX invitations_pending_email_idx")
    op.execute(
        """
        CREATE UNIQUE INDEX invitations_pending_email_key ON invitations (email)
          WHERE status = 'pending'
        """
    )
