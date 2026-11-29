"""Bind repeated checkout submissions to one order."""
from alembic import op
import sqlalchemy as sa

revision = "095_checkout_intents"
down_revision = "094_claim_workflows"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "checkout_intents",
        sa.Column("buyer_id", sa.Integer(), primary_key=True),
        sa.Column("intent_id", sa.String(36), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE")),
    )


def downgrade():
    op.drop_table("checkout_intents")
