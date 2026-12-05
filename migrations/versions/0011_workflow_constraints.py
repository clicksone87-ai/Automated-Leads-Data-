"""Extend the baseline checks to the workflow states used by the application."""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

CHECKS = [
    ("leads","status",["active","closed"],["archived","purged"]),
    ("leads","website_status",["working","broken","parked","redirect_social","none"],["verified_none","outdated"]),
    ("outreach","stage",["first","followup","replied","opted_out"],["prepared","unreachable","reserving","deleted_draft"]),
]

def change(extend):
    for table,col,old,new in CHECKS:
        name=f"ck_{table}_{col}"
        values=",".join(repr(v) for v in (old+new if extend else old))
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}, ADD CONSTRAINT {name} CHECK ({col} IN ({values})) NOT VALID")
    # Release the brief exclusive DDL locks before validation scans.
    with op.get_context().autocommit_block():
        for table,col,_,_ in CHECKS:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT ck_{table}_{col}")

def upgrade():
    change(True)

def downgrade():
    # Fail atomically before narrowing the constraints if newer states still exist.
    for table,col,_,new in CHECKS:
        values=",".join(repr(v) for v in new)
        op.execute(f"DO $$ BEGIN IF EXISTS (SELECT FROM {table} WHERE {col} IN ({values})) THEN RAISE EXCEPTION 'New workflow states exist'; END IF; END $$")
    change(False)
