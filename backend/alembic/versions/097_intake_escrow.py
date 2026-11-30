"""Track reconciliation of escrow for closed claim intake, including older orders."""
from alembic import op
import sqlalchemy as sa

revision = "097_intake_escrow"
down_revision = "096_session_push"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("orders", sa.Column("intake_escrow_checked_at", sa.DateTime(), nullable=True))
    op.create_index("ix_orders_intake_escrow", "orders", ["intake_escrow_checked_at", "deadline"])


def downgrade():
    op.drop_index("ix_orders_intake_escrow", table_name="orders")
    op.drop_column("orders", "intake_escrow_checked_at")
