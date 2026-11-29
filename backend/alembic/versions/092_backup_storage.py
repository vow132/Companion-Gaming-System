"""Record the location and credential source of each database backup."""
import sqlalchemy as sa
from alembic import op

revision = "092_backup_storage"
down_revision = "091_session_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("database_backups", sa.Column("storage_bucket", sa.String(255)))
    op.add_column("database_backups", sa.Column("storage_region", sa.String(100)))
    op.add_column("database_backups", sa.Column("dedicated_storage", sa.Boolean(), nullable=False, server_default="0"))
    op.execute("""UPDATE database_backups AS b JOIN site_settings AS s ON s.id = 1
                  SET b.storage_bucket = s.cos_bucket, b.storage_region = s.cos_region
                  WHERE b.object_key IS NOT NULL""")


def downgrade():
    op.drop_column("database_backups", "dedicated_storage")
    op.drop_column("database_backups", "storage_region")
    op.drop_column("database_backups", "storage_bucket")
