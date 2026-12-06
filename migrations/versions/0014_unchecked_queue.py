"""Seek directly to the next batch of unchecked businesses."""

from alembic import op
from sqlalchemy import text

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        valid = op.get_bind().scalar(
            text(
                "SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass('ix_unchecked_queue')"
            )
        )
        if valid is False:
            op.execute("DROP INDEX CONCURRENTLY ix_unchecked_queue")
        if not valid:
            op.execute("""
                CREATE INDEX CONCURRENTLY ix_unchecked_queue ON leads
                (age_unknown,(email IS NULL),(website IS NOT NULL),
                 created_date DESC NULLS LAST,lead_id)
                WHERE status='active' AND sanctions_hit IS FALSE AND website_checked_at IS NULL
            """)


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_unchecked_queue")
