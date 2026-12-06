"""Administrator permissions, structured audit and content moderation.

Revision ID: 100_admin_permissions
Revises: 099_staging_version_cursor
"""
from alembic import op
import sqlalchemy as sa

revision = "100_admin_permissions"
down_revision = "099_staging_version_cursor"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("admin_role", sa.String(20), nullable=False, server_default="OPERATOR"))
    op.execute("UPDATE users SET admin_role = 'SUPER_ADMIN' WHERE role = 'ADMIN'")
    op.add_column("users", sa.Column("profile_hidden", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("reviews", sa.Column("is_hidden", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("booster_services", sa.Column("moderation_hidden", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("admin_audit_logs", sa.Column("ip_address", sa.String(64)))
    op.add_column("admin_audit_logs", sa.Column("session_id", sa.String(64)))
    op.add_column("admin_audit_logs", sa.Column("target_ids", sa.JSON()))
    op.add_column("admin_audit_logs", sa.Column("changes", sa.JSON()))


def downgrade():
    for name in ("changes", "target_ids", "session_id", "ip_address"):
        op.drop_column("admin_audit_logs", name)
    op.drop_column("booster_services", "moderation_hidden")
    op.drop_column("reviews", "is_hidden")
    op.drop_column("users", "profile_hidden")
    op.drop_column("users", "admin_role")
