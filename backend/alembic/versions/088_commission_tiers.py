"""打手分成档位 + 订单费率来源

Revision ID: 088_commission_tiers
Revises: 087_smtp_email_codes
"""

import sqlalchemy as sa
from alembic import op

revision = "088_commission_tiers"
down_revision = "087_smtp_email_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "service_fee_settings",
        sa.Column("tiers_enabled", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.add_column(
        "service_fee_settings",
        sa.Column("tier_window_days", sa.Integer(), nullable=False, server_default="30"),
    )
    op.add_column("orders", sa.Column("service_fee_source", sa.String(10), nullable=True))
    op.create_table(
        "commission_tiers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("min_settled_orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("require_ace", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("fee_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("commission_tiers")
    op.drop_column("orders", "service_fee_source")
    op.drop_column("service_fee_settings", "tier_window_days")
    op.drop_column("service_fee_settings", "tiers_enabled")
