"""Public audio introductions and structured booster preferences."""
from alembic import op
import sqlalchemy as sa

revision = "105_booster_profile_audio"
down_revision = "104_backup_download_grants"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("voice_url", sa.String(500)))
    op.add_column("users", sa.Column("voice_duration_ms", sa.Integer()))
    for name in ("heroes", "rank_tags", "regular_hours"):
        op.add_column("users", sa.Column(name, sa.JSON()))


def downgrade():
    for name in ("regular_hours", "rank_tags", "heroes", "voice_duration_ms", "voice_url"):
        op.drop_column("users", name)
