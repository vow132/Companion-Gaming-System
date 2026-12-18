"""Index the active alert subset used by scanner reconciliation."""
from alembic import op

revision = "110_operational_alert_indexes"
down_revision = "109_chat_risk"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_risk_alert_active_kind", "risk_alerts", ["is_active", "kind"])


def downgrade():
    op.drop_index("ix_risk_alert_active_kind", table_name="risk_alerts")
