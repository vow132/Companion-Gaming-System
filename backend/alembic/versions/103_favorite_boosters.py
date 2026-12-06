"""Persist booster follows across devices."""
from alembic import op
import sqlalchemy as sa

revision = "103_favorite_boosters"
down_revision = "102_email_code_locks"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("favorite_boosters",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("booster_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("favorite_boosters")
