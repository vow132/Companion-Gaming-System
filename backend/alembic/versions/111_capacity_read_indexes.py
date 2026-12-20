"""Cover discovery filters, risk scans and wallet summary reads."""

from alembic import op

revision = "111_capacity_read_indexes"
down_revision = "110_operational_alert_indexes"
branch_labels = None
depends_on = None

INDEXES = (
    ("orders", "ix_orders_hall_game_created", ["status", "claim_status", "is_archived", "game_id", "created_at", "id"]),
    ("orders", "ix_orders_created_status", ["created_at", "status"]),
    ("booster_services", "ix_services_discovery_game_created", ["is_available", "moderation_hidden", "game_id", "created_at", "id"]),
    ("wallet_transactions", "ix_wallet_tx_spending_cover", ["wallet_id", "type", "amount"]),
    ("wallet_transactions", "ix_wallet_tx_wallet_id", ["wallet_id", "id"]),
    ("wallet_transactions", "ix_wallet_tx_order_type_booster", ["order_id", "type", "booster_id"]),
    ("order_after_sales", "ix_after_sales_order_created", ["order_id", "created_at"]),
)


def upgrade():
    for table, name, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade():
    for table, name, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
