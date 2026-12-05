"""Transactional directory counts, dated recycle entries and confirmed mailbox evidence."""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

ACTIVE = r"""status='active' AND NOT sanctions_hit AND
((email ~* '^[a-z0-9._%+\-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$' AND email !~* '(^((no-?reply|do-?not-?reply|test|example|placeholder)@)|@(example\.(com|net|org)|example|localhost|test\.com)$)')
OR (phone_e164 ~ '^\+[1-9][0-9]{6,14}$' AND phone_e164 !~ '([0-9])\1{6,}$|1234567890$'))"""
FLAGS = {
    "original": "true", "remaining": ACTIVE,
    "no_site": f"({ACTIVE}) AND (website IS NULL OR website_status IN ('verified_none','none','redirect_social'))",
    "broken": f"({ACTIVE}) AND website_status='broken' AND assessment_source IS NOT NULL",
    "outdated": f"({ACTIVE}) AND website_status='outdated' AND assessment_source IS NOT NULL",
    "working": f"({ACTIVE}) AND website_status='working'",
}

def counts(relation):
    return "WITH classified AS MATERIALIZED (SELECT ("+ACTIVE+") AS active,website,website_status,assessment_source FROM "+relation+") SELECT " + ",".join(f"count(*) FILTER (WHERE {condition.replace(ACTIVE, 'active')}) AS {k}" for k,condition in FLAGS.items()) + " FROM classified"

def upgrade():
    op.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS deleted_at timestamptz, ADD COLUMN IF NOT EXISTS previous_status text")
    op.execute("ALTER TABLE outreach ADD COLUMN IF NOT EXISTS verified_at timestamptz, ADD COLUMN IF NOT EXISTS gmail_message_id text")

    # Release the schema-change lock before the initial count. Readers can continue.
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_recycle_due ON leads (deleted_at,lead_id) WHERE deleted_at IS NOT NULL")
    install_counts()


def install_counts():
    op.execute("LOCK TABLE leads IN SHARE ROW EXCLUSIVE MODE")
    op.execute("CREATE TABLE directory_counts (singleton boolean PRIMARY KEY CHECK(singleton), " + ",".join(f"{k} bigint NOT NULL" for k in FLAGS) + ")")
    # The DDL lock and initial snapshot share one transaction. No transition can be missed.
    op.execute("INSERT INTO directory_counts SELECT true, snapshot.* FROM (" + counts("leads") + ") snapshot")
    for event in ("INSERT","UPDATE","DELETE"):
        names = []
        ref = []
        for label, transition, sign in (("OLD","removed",-1),("NEW","added",1)):
            if (label=="OLD" and event=="INSERT") or (label=="NEW" and event=="DELETE"):
                continue
            ref.append(f"{label} TABLE AS {transition}")
            names.append((transition,sign))
        sets=",".join(k+"=directory_counts."+k+"".join(("+" if sign>0 else "-")+name+"_delta."+k for name,sign in names) for k in FLAGS)
        joins=" CROSS JOIN ".join("("+counts(name)+") "+name+"_delta" for name,_ in names)
        name="directory_count_"+event.lower()
        op.execute(f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN UPDATE directory_counts SET {sets} FROM {joins}; RETURN NULL; END $$")
        op.execute(f"CREATE TRIGGER {name} AFTER {event} ON leads REFERENCING {' '.join(ref)} FOR EACH STATEMENT EXECUTE FUNCTION {name}()")

def downgrade():
    for event in ("insert","update","delete"):
        op.execute(f"DROP TRIGGER directory_count_{event} ON leads")
        op.execute(f"DROP FUNCTION directory_count_{event}()")
    op.execute("DROP TABLE directory_counts")
    op.execute("DROP INDEX ix_recycle_due")
    op.execute("ALTER TABLE outreach DROP COLUMN verified_at, DROP COLUMN gmail_message_id")
    op.execute("ALTER TABLE leads DROP COLUMN deleted_at, DROP COLUMN previous_status")
