"""Scope browser subscriptions to device sessions and deduplicate push delivery."""
from alembic import op
import sqlalchemy as sa

revision = "096_session_push"
down_revision = "095_checkout_intents"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("push_subscriptions", sa.Column("session_sid", sa.String(64), nullable=True))
    op.create_index("ix_push_subscriptions_session_sid", "push_subscriptions", ["session_sid"])
    # Existing endpoints have no trustworthy device binding. A signed-in browser
    # re-registers its own endpoint on its next visit.
    op.execute("UPDATE push_subscriptions SET enabled = 0")
    op.add_column("notifications", sa.Column("push_claimed_at", sa.DateTime(), nullable=True))


def downgrade():
    op.drop_column("notifications", "push_claimed_at")
    op.drop_index("ix_push_subscriptions_session_sid", table_name="push_subscriptions")
    op.drop_column("push_subscriptions", "session_sid")
