"""Persist split settlement terms and auditable invitation rebate recovery."""

from alembic import op
import sqlalchemy as sa

revision = "101_finance_marketing_guards"
down_revision = "100_admin_permissions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("order_claims", sa.Column("approved_service_fee_amount", sa.Numeric(12, 2), nullable=True))
    # Existing reviewed snapshots were created under the old fee semantics.
    # Preserve those stored agreements; new reviews explicitly separate fees.
    op.execute("""UPDATE order_claims c JOIN orders o ON o.id=c.order_id
        SET c.approved_service_fee_amount=GREATEST(o.price-c.approved_payout_amount,0)
        WHERE c.approved_payout_amount IS NOT NULL""")
    op.create_table("marketing_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("invite_min_paid", sa.Numeric(10, 2), nullable=False, server_default="20"),
        sa.Column("block_shared_device", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("block_shared_ip", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.add_column("invite_rewards", sa.Column("coupon_ids", sa.JSON(), nullable=True))
    op.add_column("invite_rewards", sa.Column("risk_reason", sa.String(255), nullable=True))
    op.add_column("invite_rewards", sa.Column("revoked_at", sa.DateTime(), nullable=True))
    op.add_column("invite_rewards", sa.Column("recovery_due", sa.Numeric(10, 2), nullable=False, server_default="0"))
    op.add_column("invite_rewards", sa.Column("recovery_collected", sa.Numeric(10, 2), nullable=False, server_default="0"))
    op.add_column("invite_rewards", sa.Column("min_paid_snapshot", sa.Numeric(10, 2), nullable=False, server_default="20"))
    op.execute("""UPDATE invite_rewards SET risk_reason='历史返利券未关联，请在退款时人工复核追回'
        WHERE coupons_issued>0 AND coupon_ids IS NULL""")
    op.execute("UPDATE orders SET game_password=NULL WHERE status IN ('COMPLETED','CANCELLED')")


def downgrade():
    for column in ("min_paid_snapshot", "recovery_collected", "recovery_due", "revoked_at", "risk_reason", "coupon_ids"):
        op.drop_column("invite_rewards", column)
    op.drop_table("marketing_settings")
    op.drop_column("order_claims", "approved_service_fee_amount")
