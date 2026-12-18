"""聊天文本风险规则和人工处理历史。"""
from alembic import op
import sqlalchemy as sa

revision = "109_chat_risk"
down_revision = "108_order_reorder_tips"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("chat_risk_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("reminder_enabled", sa.Boolean(), nullable=False),
        sa.Column("contact_terms", sa.JSON(), nullable=False),
        sa.Column("steering_terms", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("id = 1", name="singleton"))
    op.create_table("chat_risk_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("messages.id", ondelete="SET NULL")),
        sa.Column("conversation_id", sa.Integer(), sa.ForeignKey("conversations.id", ondelete="SET NULL")),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("sender_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("content_snapshot", sa.Text(), nullable=False),
        sa.Column("matched_rules", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("message_id", name="uq_chat_risk_events_message_id"),
        sa.CheckConstraint("status IN ('PENDING','ALLOWED','CONFIRMED')", name="valid_status"))
    for column in ("conversation_id", "order_id", "sender_id"):
        op.create_index(f"ix_chat_risk_events_{column}", "chat_risk_events", [column])
    op.create_index("ix_chat_risk_events_status_created", "chat_risk_events", ["status", "created_at", "id"])
    op.create_table("chat_risk_decisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("chat_risk_events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False))
    op.create_index("ix_chat_risk_decisions_event_id", "chat_risk_decisions", ["event_id"])


def downgrade():
    op.drop_table("chat_risk_decisions")
    op.drop_table("chat_risk_events")
    op.drop_table("chat_risk_settings")
