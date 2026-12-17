"""Ratings of answers, by the people who asked

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE query_feedback (
          tenant_id   uuid NOT NULL,
          query_id    uuid NOT NULL,
          user_id     uuid NOT NULL REFERENCES users(id),
          rating      smallint NOT NULL
                      CONSTRAINT query_feedback_rating_check CHECK (rating IN (-1, 1)),
          comment     text
                      CONSTRAINT query_feedback_comment_check
                      CHECK (length(comment) BETWEEN 1 AND 1000),
          created_at  timestamptz NOT NULL DEFAULT now(),
          updated_at  timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (tenant_id, query_id),
          FOREIGN KEY (tenant_id, query_id) REFERENCES queries (tenant_id, id) ON DELETE CASCADE
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE query_feedback")
