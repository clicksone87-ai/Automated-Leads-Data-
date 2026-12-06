"""Track opening the prepared chat independently of confirming a send."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("outreach", sa.Column("whatsapp_opened_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("outreach", "whatsapp_opened_at")
