"""记录钱包流水冻结池和保证金池变化。

Revision ID: 118_wallet_tx_pool_deltas
Revises: 117_chat_private_pair_unique
"""

from alembic import op
import sqlalchemy as sa


revision = "118_wallet_tx_pool_deltas"
down_revision = "117_chat_private_pair_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 不回填历史行：NULL 表示无法确定当时的分池变化。
    op.add_column(
        "wallet_transactions",
        sa.Column(
            "frozen_delta",
            sa.Numeric(precision=12, scale=2),
            nullable=True,
        ),
    )
    op.add_column(
        "wallet_transactions",
        sa.Column(
            "deposit_delta",
            sa.Numeric(precision=12, scale=2),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("wallet_transactions", "deposit_delta")
    op.drop_column("wallet_transactions", "frozen_delta")
