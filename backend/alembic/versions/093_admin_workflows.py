"""Record channel transit, reconciliation, verified media copies and deposit adjustments."""
import sqlalchemy as sa
from alembic import op

revision = "093_admin_workflows"
down_revision = "092_backup_storage"
branch_labels = None
depends_on = None

_PRE_MARKETING = (
    "'ORDER_INCOME','ADMIN_ADJUST','WITHDRAWAL_FREEZE',"
    "'WITHDRAWAL_REFUND','WITHDRAWAL_PAID',"
    "'ESCROW_HOLD','ESCROW_RELEASE','ORDER_PAYMENT',"
    "'DEPOSIT_HOLD','DEPOSIT_RELEASE','COMPENSATION_DEDUCT','RECHARGE',"
    "'DEPOSIT_TRANSFER_IN','DEPOSIT_TRANSFER_OUT',"
    "'CANCEL_COMPENSATION_IN','CANCEL_COMPENSATION_DEDUCT',"
    "'AFTERSALE_DEDUCTION','AFTERSALE_REFUND','AFTERSALE_DEPOSIT_DEDUCTION',"
    "'RECHARGE_REVERSAL','SERVICE_FEE_SETTLE'"
)
_WALLET_TYPES = _PRE_MARKETING + ",'COUPON_SUBSIDY','COUPON_SUBSIDY_REVERSAL'"


def upgrade():
    op.add_column("withdrawal_requests", sa.Column("in_transit_at", sa.DateTime()))
    op.add_column("withdrawal_requests", sa.Column("receipt_issue", sa.String(160)))
    op.add_column("withdrawal_payout_batches", sa.Column("receipt_exceptions", sa.JSON()))
    op.add_column("withdrawal_payout_batches", sa.Column("unresolved_rows", sa.Integer(), nullable=False, server_default="0"))
    op.execute("ALTER TABLE withdrawal_payout_batches MODIFY status ENUM('OPEN','CLOSED','PARTIAL') NOT NULL DEFAULT 'OPEN'")
    op.execute("""UPDATE withdrawal_requests w JOIN withdrawal_payout_batches b ON w.payout_batch_id=b.id
                  SET w.in_transit_at=COALESCE(b.exported_at, b.imported_at)
                  WHERE w.status IN ('PENDING','APPROVED')""")
    op.execute("""UPDATE withdrawal_payout_batches b SET b.status='PARTIAL'
                  WHERE b.status='CLOSED' AND EXISTS (SELECT 1 FROM withdrawal_requests w
                  WHERE w.payout_batch_id=b.id AND w.status IN ('PENDING','APPROVED'))""")
    for name, length in (("target_bucket", 255), ("target_region", 100), ("sha256", 64)):
        op.add_column("storage_migrations", sa.Column(name, sa.String(length)))
    op.execute(f"ALTER TABLE wallet_transactions MODIFY COLUMN type ENUM({_WALLET_TYPES},'ADMIN_DEPOSIT_IN','ADMIN_DEPOSIT_OUT') NOT NULL")
    op.execute("""UPDATE wallet_transactions SET type='ADMIN_DEPOSIT_IN'
                  WHERE type='DEPOSIT_TRANSFER_IN' AND amount>0 AND balance_after=balance_before""")
    op.execute("""UPDATE wallet_transactions SET type='ADMIN_DEPOSIT_OUT'
                  WHERE type='DEPOSIT_TRANSFER_OUT' AND amount<0 AND balance_after=balance_before""")


def downgrade():
    op.execute("UPDATE wallet_transactions SET type='DEPOSIT_TRANSFER_IN' WHERE type='ADMIN_DEPOSIT_IN'")
    op.execute("UPDATE wallet_transactions SET type='DEPOSIT_TRANSFER_OUT' WHERE type='ADMIN_DEPOSIT_OUT'")
    op.execute(f"ALTER TABLE wallet_transactions MODIFY COLUMN type ENUM({_WALLET_TYPES}) NOT NULL")
    for name in ("target_bucket", "target_region", "sha256"):
        op.drop_column("storage_migrations", name)
    op.execute("UPDATE withdrawal_payout_batches SET status='OPEN' WHERE status='PARTIAL'")
    op.execute("ALTER TABLE withdrawal_payout_batches MODIFY status ENUM('OPEN','CLOSED') NOT NULL DEFAULT 'OPEN'")
    op.drop_column("withdrawal_payout_batches", "receipt_exceptions")
    op.drop_column("withdrawal_payout_batches", "unresolved_rows")
    op.drop_column("withdrawal_requests", "receipt_issue")
    op.drop_column("withdrawal_requests", "in_transit_at")
