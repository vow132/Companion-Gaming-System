"""Serialize email issuance across workers, including a recipient's first code."""

from alembic import op
import sqlalchemy as sa

revision = "102_email_code_locks"
down_revision = "101_finance_marketing_guards"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("email_code_locks", sa.Column("key", sa.String(64), primary_key=True),
                    sa.Column("touched_at", sa.DateTime(), nullable=False))


def downgrade():
    op.drop_table("email_code_locks")
