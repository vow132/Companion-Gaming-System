"""Snapshot order funding policy and enforce nonnegative wallet balances."""
import sqlalchemy as sa
from alembic import op

revision = "090_wallet_invariants"
down_revision = "089_marketing"
branch_labels = None
depends_on = None

_BALANCES = ("available", "frozen", "deposit")


def upgrade():
    # Check before any DDL. Existing accounting discrepancies require reconciliation.
    bad = op.get_bind().execute(sa.text(
        "SELECT id FROM wallets WHERE available_balance < 0 OR frozen_balance < 0 "
        "OR deposit_balance < 0 LIMIT 1"
    )).first()
    if bad:
        raise RuntimeError(f"Reconcile negative wallet balance for wallet {bad[0]} before upgrading")
    with op.batch_alter_table("wallets") as batch:
        for balance in _BALANCES:
            batch.create_check_constraint(f"ck_wallet_{balance}_nonnegative", f"{balance}_balance >= 0")
    op.add_column("withdrawal_payout_batches", sa.Column("exported_at", sa.DateTime(), nullable=True))
    # Previous versions did not record exports. Preserve existing batches as read-only.
    op.execute("UPDATE withdrawal_payout_batches SET exported_at = created_at")
    op.add_column("orders", sa.Column("requires_escrow", sa.Boolean(), nullable=True))
    op.execute("""
        UPDATE orders SET requires_escrow = CASE WHEN EXISTS
          (SELECT 1 FROM wallet_transactions t WHERE t.order_id = orders.id
           AND t.type IN ('ESCROW_HOLD', 'COUPON_SUBSIDY'))
          OR EXISTS (SELECT 1 FROM users u WHERE u.id = orders.user_id AND u.role <> 'ADMIN')
          THEN 1 ELSE 0 END
    """)


def downgrade():
    op.drop_column("withdrawal_payout_batches", "exported_at")
    op.drop_column("orders", "requires_escrow")
    with op.batch_alter_table("wallets") as batch:
        for balance in _BALANCES:
            batch.drop_constraint(f"ck_wallet_{balance}_nonnegative", type_="check")
