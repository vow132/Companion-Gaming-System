"""Append DEPOSIT_REHOLD to the wallet transaction ENUM.

Downgrade is supported only when no DEPOSIT_REHOLD ledger entries exist.
Existing financial ledger entries must not be deleted or silently retyped.
"""

import sqlalchemy as sa
from alembic import op


revision = "119_wallet_tx_deposit_rehold"
down_revision = "118_wallet_tx_pool_deltas"
branch_labels = None
depends_on = None


_OLD_TYPES = (
    "'ORDER_INCOME','ADMIN_ADJUST','WITHDRAWAL_FREEZE',"
    "'WITHDRAWAL_REFUND','WITHDRAWAL_PAID',"
    "'ESCROW_HOLD','ESCROW_RELEASE','ORDER_PAYMENT',"
    "'DEPOSIT_HOLD','DEPOSIT_RELEASE','COMPENSATION_DEDUCT',"
    "'RECHARGE','DEPOSIT_TRANSFER_IN','DEPOSIT_TRANSFER_OUT',"
    "'CANCEL_COMPENSATION_IN','CANCEL_COMPENSATION_DEDUCT',"
    "'AFTERSALE_DEDUCTION','AFTERSALE_REFUND',"
    "'AFTERSALE_DEPOSIT_DEDUCTION','RECHARGE_REVERSAL',"
    "'SERVICE_FEE_SETTLE','COUPON_SUBSIDY','COUPON_SUBSIDY_REVERSAL',"
    "'ADMIN_DEPOSIT_IN','ADMIN_DEPOSIT_OUT','TIP_PAYMENT','TIP_INCOME'"
)


def upgrade():
    op.execute(
        "ALTER TABLE wallet_transactions MODIFY COLUMN type "
        f"ENUM({_OLD_TYPES},'DEPOSIT_REHOLD') NOT NULL"
    )


def downgrade():
    # MySQL DDL implicitly commits. Stop writers before downgrading so that
    # no DEPOSIT_REHOLD row can appear between this check and the ALTER.
    #
    # Removing an ENUM value that is still used would either fail under strict
    # SQL mode or risk coercing ledger data under permissive SQL mode.
    # Do not convert these entries to DEPOSIT_HOLD: its unique key does not
    # model repeated reholds. Do not convert to ADMIN_ADJUST either: the old
    # compensation accounting would no longer recognize the remaining hold.
    has_rehold = op.get_bind().execute(
        sa.text(
            "SELECT 1 FROM wallet_transactions "
            "WHERE type = 'DEPOSIT_REHOLD' LIMIT 1"
        )
    ).scalar()

    if has_rehold is not None:
        raise RuntimeError(
            "Cannot downgrade 119_wallet_tx_deposit_rehold: "
            "DEPOSIT_REHOLD ledger entries exist. "
            "Keep the expanded ENUM and use an audited rollback plan."
        )

    op.execute(
        "ALTER TABLE wallet_transactions MODIFY COLUMN type "
        f"ENUM({_OLD_TYPES}) NOT NULL"
    )
