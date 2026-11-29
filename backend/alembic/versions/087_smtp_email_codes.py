"""SMTP 配置 + 邮箱验证码（注册 / 登录二次验证）

Revision ID: 087_smtp_email_codes
Revises: 086_missing_model_indexes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "087_smtp_email_codes"
down_revision: str | None = "086_missing_model_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    sa.Column("smtp_host", sa.String(255), nullable=True),
    sa.Column("smtp_port", sa.Integer(), nullable=True),
    sa.Column("smtp_security", sa.String(10), nullable=False, server_default="ssl"),
    sa.Column("smtp_username", sa.String(255), nullable=True),
    sa.Column("smtp_password", sa.String(512), nullable=True),
    sa.Column("smtp_from_email", sa.String(255), nullable=True),
    sa.Column("smtp_from_name", sa.String(100), nullable=True),
    sa.Column("smtp_verified_at", sa.DateTime(), nullable=True),
    sa.Column("register_email_code_enabled", sa.Boolean(), nullable=False, server_default="1"),
    sa.Column("login_email_code_enabled", sa.Boolean(), nullable=False, server_default="1"),
)


def upgrade() -> None:
    for column in _COLUMNS:
        op.add_column("site_settings", column.copy())
    op.create_table(
        "email_codes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("challenge_id", sa.String(64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("ip_address", sa.String(64), nullable=True),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_email_codes_email_purpose_created", "email_codes", ["email", "purpose", "created_at"]
    )
    op.create_index("ix_email_codes_created_at", "email_codes", ["created_at"])
    op.create_index("ix_email_codes_challenge_id", "email_codes", ["challenge_id"])


def downgrade() -> None:
    op.drop_table("email_codes")
    for column in reversed(_COLUMNS):
        op.drop_column("site_settings", column.name)
