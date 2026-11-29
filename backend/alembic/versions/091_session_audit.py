"""Rotate refresh credentials per device and record admin changes."""
from alembic import op
import sqlalchemy as sa

revision = "091_session_audit"
down_revision = "090_wallet_invariants"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("user_sessions", sa.Column("refresh_generation", sa.Integer(), nullable=False, server_default="0"))
    op.create_table("admin_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("path", sa.String(512), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_admin_audit_logs_actor_id", "admin_audit_logs", ["actor_id"])


def downgrade():
    op.drop_table("admin_audit_logs")
    op.drop_column("user_sessions", "refresh_generation")
