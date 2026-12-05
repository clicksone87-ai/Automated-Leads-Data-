"""Persist stable import exclusions and speed up targeted workspace queries."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE import_exclusions (
        source text NOT NULL, record_key text NOT NULL,
        PRIMARY KEY(source,record_key))""")
    op.execute("""CREATE FUNCTION workspace_clear_permission() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.email IS DISTINCT FROM OLD.email OR NEW.country_iso2 IS DISTINCT FROM OLD.country_iso2 THEN
        NEW.email_permission := NULL;
      END IF;
      IF NEW.phone_e164 IS DISTINCT FROM OLD.phone_e164 OR NEW.whatsapp_number IS DISTINCT FROM OLD.whatsapp_number
         OR NEW.country_iso2 IS DISTINCT FROM OLD.country_iso2 THEN
        NEW.whatsapp_permission := NULL;
      END IF;
      IF NEW.website IS DISTINCT FROM OLD.website THEN NEW.assessment_source := NULL; END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER workspace_contact_change BEFORE UPDATE OF email, phone_e164,
        whatsapp_number, country_iso2, website ON leads FOR EACH ROW EXECUTE FUNCTION workspace_clear_permission()""")
    op.execute("CREATE INDEX ix_leads_archived ON leads(lead_id) WHERE status='archived'")
    op.execute(
        "CREATE INDEX ix_leads_approved ON leads(country_iso2,lead_id) WHERE email_permission IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX ix_leads_wa_approved ON leads(country_iso2,lead_id) WHERE whatsapp_permission IS NOT NULL"
    )


def downgrade():
    op.execute("DROP INDEX ix_leads_wa_approved,ix_leads_approved,ix_leads_archived")
    op.execute("DROP TRIGGER workspace_contact_change ON leads")
    op.execute("DROP FUNCTION workspace_clear_permission()")
    op.drop_table("import_exclusions")
