"""Add nullable status_code column to admin_audit_logs.

Revision ID: 120_admin_audit_status_code
Revises: 119_wallet_tx_deposit_rehold
"""

import sqlalchemy as sa
from alembic import op


revision = "120_admin_audit_status_code"
down_revision = "119_wallet_tx_deposit_rehold"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "admin_audit_logs",
        sa.Column("status_code", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("admin_audit_logs", "status_code")
