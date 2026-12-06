"""Durable one-time backup download grants."""
from alembic import op
import sqlalchemy as sa

revision = "104_backup_download_grants"
down_revision = "103_favorite_boosters"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("backup_download_grants",
        sa.Column("jti", sa.String(32), primary_key=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime()),
    )
    op.create_index("ix_backup_download_grants_expires_at", "backup_download_grants", ["expires_at"])


def downgrade():
    op.drop_table("backup_download_grants")
