"""公开新单广播：一单一行 + 稀疏已读，替代「每个在线打手一行通知」

Revision ID: 085_order_broadcasts
Revises: 084_notification_retention_index
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "085_order_broadcasts"
down_revision: str | None = "084_notification_retention_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_broadcasts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "publisher_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("requires_ace", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("link", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index("ix_order_broadcasts_publisher_id", "order_broadcasts", ["publisher_id"])
    op.create_index("ix_order_broadcasts_created_at", "order_broadcasts", ["created_at"])
    op.create_table(
        "order_broadcast_reads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "broadcast_id",
            sa.Integer(),
            sa.ForeignKey("order_broadcasts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "broadcast_id", name="uq_order_broadcast_reads_user_broadcast"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_order_broadcast_reads_broadcast_id", "order_broadcast_reads", ["broadcast_id"]
    )
    op.add_column("users", sa.Column("broadcast_read_cursor", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "broadcast_read_cursor")
    op.drop_table("order_broadcast_reads")
    op.drop_table("order_broadcasts")
