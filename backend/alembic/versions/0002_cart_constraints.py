"""Persist MCP cart restrictions."""
import sqlalchemy as sa

from alembic import op

revision = "0002_cart_constraints"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("carts", sa.Column("exclude_allergens_json", sa.Text(), server_default="[]", nullable=False))
    op.add_column("carts", sa.Column("max_total", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("carts", "max_total")
    op.drop_column("carts", "exclude_allergens_json")
