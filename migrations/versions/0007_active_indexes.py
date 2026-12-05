"""Build active-list indexes without holding an application write lock."""

from alembic import op
from sqlalchemy import text

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

ACTIVE = "status = 'active' AND NOT sanctions_hit AND ((email ~* '^[a-z0-9._%+\\-]+@[a-z0-9-]+(\\.[a-z0-9-]+)+$' AND email !~* '(^((no-?reply|do-?not-?reply|test|example|placeholder)@)|@(example\\.(com|net|org)|example|localhost|test\\.com)$)') OR (phone_e164 ~ '^\\+[1-9][0-9]{6,14}$' AND phone_e164 !~ '([0-9])\\1{6,}$|1234567890$'))"
INDEXES = {
    "ix_active_lead_id": "(lead_id)",
    "ix_active_country_id": "(country_iso2, lead_id)",
    "ix_active_website_id": "(website_status, lead_id)",
    "ix_active_newest": "(age_unknown, created_date DESC NULLS LAST, lead_id)",
}


def upgrade():
    with op.get_context().autocommit_block():
        for name, keys in INDEXES.items():
            valid = op.get_bind().scalar(
                text("SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass(:name)"),
                {"name": name},
            )
            if valid:
                continue
            if valid is False:
                op.execute(f"DROP INDEX CONCURRENTLY {name}")
            op.execute(f"CREATE INDEX CONCURRENTLY {name} ON leads {keys} WHERE {ACTIVE}")


def downgrade():
    with op.get_context().autocommit_block():
        for name in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
