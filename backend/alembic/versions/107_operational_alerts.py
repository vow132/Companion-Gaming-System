"""Recurring work mode and site operational alerts."""
from alembic import op
import sqlalchemy as sa

revision = "107_operational_alerts"
down_revision = "106_voice_onboarding_history"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("work_availability_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("auto_enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_table("operational_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("unclaimed_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("unclaimed_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("risk_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("minimum_sample", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("cancellation_rate", sa.Numeric(5, 2), nullable=False, server_default="30"),
        sa.Column("refund_rate", sa.Numeric(5, 2), nullable=False, server_default="20"),
        sa.Column("dispute_count", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_table("risk_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dedup_key", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("subject_role", sa.String(20), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="OPEN"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("episode", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("first_triggered_at", sa.DateTime(), nullable=False),
        sa.Column("last_triggered_at", sa.DateTime(), nullable=False),
        sa.Column("recovered_at", sa.DateTime()),
        sa.Column("closed_at", sa.DateTime()),
        sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("dedup_key", name="uq_risk_alert_dedup"))
    op.create_index("ix_risk_alerts_subject_id", "risk_alerts", ["subject_id"])
    op.create_index("ix_risk_alert_status_kind", "risk_alerts", ["status", "kind"])
    op.create_table("risk_alert_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("risk_alerts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("episode", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("note", sa.String(500)),
        sa.Column("snapshot", sa.JSON()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_risk_alert_actions_alert_id", "risk_alert_actions", ["alert_id"])
    op.execute("INSERT INTO operational_settings (id) VALUES (1)")


def downgrade():
    op.drop_table("risk_alert_actions")
    op.drop_table("risk_alerts")
    op.drop_table("operational_settings")
    op.drop_table("work_availability_preferences")
