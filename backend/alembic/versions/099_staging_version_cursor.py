"""Track both cursors when reclaiming versioned staging objects."""

from alembic import op
import sqlalchemy as sa

revision = "099_staging_version_cursor"
down_revision = "098_direct_upload_reservations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "upload_targets",
        sa.Column("scan_version_marker", sa.String(1024), nullable=False, server_default=""),
    )


def downgrade():
    op.drop_column("upload_targets", "scan_version_marker")
