"""Trigram search across the five fields exposed by the lead directory."""

from alembic import op
from sqlalchemy import text

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

ACTIVE = "status = 'active' AND NOT sanctions_hit AND ((email ~* '^[a-z0-9._%+\\-]+@[a-z0-9-]+(\\.[a-z0-9-]+)+$' AND email !~* '(^((no-?reply|do-?not-?reply|test|example|placeholder)@)|@(example\\.(com|net|org)|example|localhost|test\\.com)$)') OR (phone_e164 ~ '^\\+[1-9][0-9]{6,14}$' AND phone_e164 !~ '([0-9])\\1{6,}$|1234567890$'))"
DOCUMENT = "coalesce(name, '') || chr(31) || coalesce(email, '') || chr(31) || coalesce(domain, '') || chr(31) || coalesce(phone_e164, '') || chr(31) || coalesce(postcode, '')"


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    with op.get_context().autocommit_block():
        valid = op.get_bind().scalar(
            text("SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass('ix_active_search')")
        )
        if valid is False:
            op.execute("DROP INDEX CONCURRENTLY ix_active_search")
        if not valid:
            op.execute(
                f"CREATE INDEX CONCURRENTLY ix_active_search ON leads USING gin (({DOCUMENT}) gin_trgm_ops) WHERE {ACTIVE}"
            )


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_active_search")
