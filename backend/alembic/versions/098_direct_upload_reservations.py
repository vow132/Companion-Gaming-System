"""Bound browser uploads and persist cleanup destinations.

Revision ID: 098_direct_upload_reservations
Revises: 097_intake_escrow
"""

from alembic import op
import sqlalchemy as sa

revision = "098_direct_upload_reservations"
down_revision = "097_intake_escrow"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "upload_targets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("encrypted_config", sa.Text(), nullable=False),
        sa.Column("scan_marker", sa.String(500), nullable=False),
    )
    op.create_table(
        "direct_uploads",
        sa.Column("object_key", sa.String(255), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("target_id", sa.String(64), sa.ForeignKey("upload_targets.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("cleanup_after", sa.DateTime(), nullable=False),
        sa.Column("committed", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_direct_upload_user", "direct_uploads", ["user_id"])
    op.create_index("ix_direct_upload_cleanup", "direct_uploads", ["cleanup_after"])


def downgrade():
    op.drop_table("direct_uploads")
    op.drop_table("upload_targets")
