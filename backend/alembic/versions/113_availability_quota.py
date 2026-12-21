"""Opt-in availability display based on current claim capacity."""
from alembic import op
import sqlalchemy as sa

revision = "113_availability_quota"
down_revision = "111_capacity_read_indexes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("work_availability_preferences", sa.Column("auto_busy_at_quota", sa.Boolean(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("work_availability_preferences", "auto_busy_at_quota")
