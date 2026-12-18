"""Trace original orders and post independent balance tips atomically."""
import sqlalchemy as sa
from alembic import op

revision = "108_order_reorder_tips"
down_revision = "107_operational_alerts"
branch_labels = None
depends_on = None

_OLD_TYPES = (
    "'ORDER_INCOME','ADMIN_ADJUST','WITHDRAWAL_FREEZE','WITHDRAWAL_REFUND','WITHDRAWAL_PAID',"
    "'ESCROW_HOLD','ESCROW_RELEASE','ORDER_PAYMENT','DEPOSIT_HOLD','DEPOSIT_RELEASE','COMPENSATION_DEDUCT',"
    "'RECHARGE','DEPOSIT_TRANSFER_IN','DEPOSIT_TRANSFER_OUT','CANCEL_COMPENSATION_IN','CANCEL_COMPENSATION_DEDUCT',"
    "'AFTERSALE_DEDUCTION','AFTERSALE_REFUND','AFTERSALE_DEPOSIT_DEDUCTION','RECHARGE_REVERSAL',"
    "'SERVICE_FEE_SETTLE','COUPON_SUBSIDY','COUPON_SUBSIDY_REVERSAL','ADMIN_DEPOSIT_IN','ADMIN_DEPOSIT_OUT'"
)


def upgrade():
    op.add_column("orders", sa.Column("source_order_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_orders_source_order", "orders", "orders", ["source_order_id"], ["id"], ondelete="NO ACTION")
    op.create_index("ix_orders_source_order_id", "orders", ["source_order_id"])
    op.create_table("order_tips",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="NO ACTION"), nullable=False),
        sa.Column("sender_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="NO ACTION"), nullable=False),
        sa.Column("recipient_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="NO ACTION"), nullable=False),
        sa.Column("sender_name", sa.String(100), nullable=False),
        sa.Column("recipient_name", sa.String(100), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("service_fee", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("idempotency_key", sa.String(36), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sender_id", "idempotency_key", name="uq_order_tip_sender_key"),
        sa.CheckConstraint("amount >= 0.01 AND amount <= 500", name="ck_order_tip_amount"),
        sa.CheckConstraint("service_fee = 0", name="ck_order_tip_zero_fee"),
        sa.CheckConstraint("sender_id <> recipient_id", name="ck_order_tip_not_self"),
    )
    op.create_index("ix_order_tip_order_created", "order_tips", ["order_id", "created_at", "id"])
    op.create_index("ix_order_tip_recipient_created", "order_tips", ["recipient_id", "created_at"])
    op.execute(f"ALTER TABLE wallet_transactions MODIFY COLUMN type ENUM({_OLD_TYPES},'TIP_PAYMENT','TIP_INCOME') NOT NULL")
    op.add_column("wallet_transactions", sa.Column("tip_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_wallet_tx_tip", "wallet_transactions", "order_tips", ["tip_id"], ["id"], ondelete="NO ACTION")
    op.create_unique_constraint("uq_wallet_tx_tip_type", "wallet_transactions", ["tip_id", "type"])
    op.create_check_constraint("ck_wallet_tx_tip_context", "wallet_transactions",
        "(tip_id IS NULL AND type NOT IN ('TIP_PAYMENT', 'TIP_INCOME')) OR "
        "(tip_id IS NOT NULL AND type IN ('TIP_PAYMENT', 'TIP_INCOME'))")


def downgrade():
    op.drop_constraint("ck_wallet_tx_tip_context", "wallet_transactions", type_="check")
    # Remove the FK before its supporting unique index, then permit both entries
    # of one tip to become ADMIN_ADJUST without colliding on (tip_id, type).
    op.drop_constraint("fk_wallet_tx_tip", "wallet_transactions", type_="foreignkey")
    op.drop_constraint("uq_wallet_tx_tip_type", "wallet_transactions", type_="unique")
    # Preserve both signed ledger entries and their original tip identifiers on rollback.
    op.execute("UPDATE wallet_transactions SET remark=LEFT(CONCAT(COALESCE(remark,''),' [打赏回滚 #',tip_id,']'),255), "
               "type='ADMIN_ADJUST' WHERE type IN ('TIP_PAYMENT','TIP_INCOME')")
    op.drop_column("wallet_transactions", "tip_id")
    op.execute(f"ALTER TABLE wallet_transactions MODIFY COLUMN type ENUM({_OLD_TYPES}) NOT NULL")
    op.drop_table("order_tips")
    op.drop_constraint("fk_orders_source_order", "orders", type_="foreignkey")
    op.drop_index("ix_orders_source_order_id", table_name="orders")
    op.drop_column("orders", "source_order_id")
