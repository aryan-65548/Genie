"""Store Genie conversations and the approval each user is being asked for."""
import sqlalchemy as sa

from alembic import op

revision = "0003_genie_chat"
down_revision = "0002_cart_constraints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_sessions",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("exclude_allergens_json", sa.Text(), nullable=False),
        sa.Column("diet", sa.String(20), nullable=True),
        sa.Column("max_total", sa.Integer(), nullable=True),
        sa.Column("pending_json", sa.Text(), nullable=True),
    )
    op.create_table(
        "chat_turns",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_text", sa.Text(), nullable=False),
        sa.Column("reply", sa.Text(), nullable=False),
        sa.Column("steps_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_chat_turns_user_id", "chat_turns", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_chat_turns_user_id", table_name="chat_turns")
    op.drop_table("chat_turns")
    op.drop_table("chat_sessions")
