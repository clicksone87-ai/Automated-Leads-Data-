"""Add workspace state, permission evidence, mailbox ownership and active-list indexes."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE TABLE workspace_state (key text PRIMARY KEY, value jsonb NOT NULL)")
    op.execute("""CREATE TABLE mailboxes (
        slot integer PRIMARY KEY, email text UNIQUE, label text, provider text NOT NULL DEFAULT 'gmail',
        enabled boolean NOT NULL DEFAULT false, draft_limit integer NOT NULL DEFAULT 0,
        inventory_limit integer NOT NULL DEFAULT 0, operating_limit integer NOT NULL DEFAULT 0,
        last_sync timestamptz, error text)""")
    op.execute("INSERT INTO mailboxes(slot) SELECT generate_series(1,5)")
    op.execute(
        "UPDATE mailboxes SET email='clicksone87@gmail.com', label='Primary Gmail' WHERE slot=1"
    )
    op.execute(
        "ALTER TABLE leads ADD COLUMN email_permission text, ADD COLUMN whatsapp_permission text, ADD COLUMN assessment_source text"
    )
    op.execute(
        "ALTER TABLE outreach ADD COLUMN mailbox_id integer REFERENCES mailboxes(slot), ADD COLUMN prepared_body text"
    )
    op.execute("UPDATE outreach SET mailbox_id=1 WHERE channel='email'")


def downgrade():
    op.execute("ALTER TABLE outreach DROP COLUMN mailbox_id, DROP COLUMN prepared_body")
    op.execute(
        "ALTER TABLE leads DROP COLUMN email_permission, DROP COLUMN whatsapp_permission, DROP COLUMN assessment_source"
    )
    op.drop_table("mailboxes")
    op.drop_table("workspace_state")
