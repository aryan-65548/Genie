"""Let people add a name to their account."""
import sqlalchemy as sa

from alembic import op

revision = "0005_profile_name"
down_revision = "0004_chats_and_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("name", sa.String(60), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("profiles", "name")
