"""Keep every conversation separately, and record online payments."""
import uuid

import sqlalchemy as sa

from alembic import op

revision = "0004_chats_and_payments"
down_revision = "0003_genie_chat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conversations = op.create_table(
        "conversations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("exclude_allergens_json", sa.Text(), nullable=False),
        sa.Column("diet", sa.String(20), nullable=True),
        sa.Column("max_total", sa.Integer(), nullable=True),
        sa.Column("pending_json", sa.Text(), nullable=True),
    )
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])
    op.add_column("chat_turns", sa.Column("conversation_id", sa.String(36), nullable=True))

    # Each user had one running chat. It becomes their first saved conversation, with the limits they stated.
    db = op.get_bind()
    turns = sa.table(
        "chat_turns",
        sa.column("id", sa.Integer),
        sa.column("user_id", sa.String),
        sa.column("conversation_id", sa.String),
        sa.column("user_text", sa.Text),
        sa.column("created_at", sa.DateTime),
    )
    sessions = sa.table(
        "chat_sessions",
        *[sa.column(name) for name in ("user_id", "exclude_allergens_json", "diet", "max_total", "pending_json")],
    )
    limits = {row.user_id: row for row in db.execute(sa.select(sessions))}
    first = sa.select(sa.func.min(turns.c.id), sa.func.max(turns.c.created_at)).group_by(turns.c.user_id)
    for first_id, updated_at in db.execute(first).all():
        user_id, text = db.execute(sa.select(turns.c.user_id, turns.c.user_text).where(turns.c.id == first_id)).one()
        saved, conversation_id = limits.get(user_id), str(uuid.uuid4())
        db.execute(
            conversations.insert().values(
                id=conversation_id,
                user_id=user_id,
                title=text[:80],
                updated_at=updated_at,
                exclude_allergens_json=saved.exclude_allergens_json if saved else "[]",
                diet=saved.diet if saved else None,
                max_total=saved.max_total if saved else None,
                pending_json=saved.pending_json if saved else None,
            )
        )
        db.execute(turns.update().where(turns.c.user_id == user_id).values(conversation_id=conversation_id))

    with op.batch_alter_table("chat_turns") as batch:
        batch.alter_column("conversation_id", existing_type=sa.String(36), nullable=False)
        batch.create_foreign_key(
            "fk_chat_turns_conversation_id", "conversations", ["conversation_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_index("ix_chat_turns_conversation_id", ["conversation_id"])
    op.drop_table("chat_sessions")

    op.create_table(
        "payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gateway_order_id", sa.String(64), nullable=False, unique=True),
        sa.Column("gateway_payment_id", sa.String(64), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_payments_user_id", "payments", ["user_id"])
    op.create_index("ix_payments_order_id", "payments", ["order_id"])


def downgrade() -> None:
    op.drop_table("payments")
    op.create_table(
        "chat_sessions",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("exclude_allergens_json", sa.Text(), nullable=False),
        sa.Column("diet", sa.String(20), nullable=True),
        sa.Column("max_total", sa.Integer(), nullable=True),
        sa.Column("pending_json", sa.Text(), nullable=True),
    )
    with op.batch_alter_table("chat_turns") as batch:
        batch.drop_index("ix_chat_turns_conversation_id")
        batch.drop_constraint("fk_chat_turns_conversation_id", type_="foreignkey")
        batch.drop_column("conversation_id")
    op.drop_table("conversations")
