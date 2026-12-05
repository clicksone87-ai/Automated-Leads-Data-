"""Seek directly to reviewed website problems."""
from alembic import op
from sqlalchemy import text

revision="0012"
down_revision="0011"
branch_labels=None
depends_on=None

def upgrade():
    with op.get_context().autocommit_block():
        valid=op.get_bind().scalar(text("SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass('ix_reviewed_website')"))
        if valid is False:
            op.execute("DROP INDEX CONCURRENTLY ix_reviewed_website")
        if not valid:
            op.execute("CREATE INDEX CONCURRENTLY ix_reviewed_website ON leads(website_status,lead_id) WHERE assessment_source IS NOT NULL")
        op.execute("ANALYZE leads (assessment_source,website_status,deleted_at)")

def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_reviewed_website")
