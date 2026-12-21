"""Copy-only archives with original IDs and verified batch manifests."""

from alembic import op
import sqlalchemy as sa

revision = "116_history_archives"
down_revision = "115_admin_governance"
branch_labels = None
depends_on = None

SOURCES = ("messages", "admin_audit_logs", "orders", "order_claims", "wallet_transactions")


def upgrade():
    op.create_table("archive_batches", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("batch_id", sa.String(32), nullable=False, unique=True),
                    sa.Column("source_table", sa.String(64), nullable=False), sa.Column("cutoff", sa.DateTime(), nullable=False),
                    sa.Column("first_id", sa.Integer(), nullable=False), sa.Column("last_id", sa.Integer(), nullable=False),
                    sa.Column("row_count", sa.Integer(), nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
                    sa.Column("amount_total", sa.String(64), nullable=False), sa.Column("verified_at", sa.DateTime(), nullable=False))
    for source in SOURCES:
        table = f"{source}_archive"
        op.create_table(table, sa.Column("id", sa.Integer(), primary_key=True), sa.Column("payload", sa.JSON(), nullable=False),
                        sa.Column("batch_id", sa.String(32), nullable=False),
                        sa.Column("archived_at", sa.DateTime(), server_default=sa.func.now(), nullable=False))
        op.create_index(f"ix_{source}_archive_batch", table, ["batch_id"])


def downgrade():
    for source in reversed(SOURCES):
        op.drop_table(f"{source}_archive")
    op.drop_table("archive_batches")
