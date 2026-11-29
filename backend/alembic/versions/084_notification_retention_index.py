"""notifications(created_at)：普通通知保留期清理按创建时间范围删除

Revision ID: 084_notification_retention_index
Revises: 083_encrypt_payment_secrets
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import inspect as sa_inspect

revision: str = "084_notification_retention_index"
down_revision: str | None = "083_encrypt_payment_secrets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ix_notifications_created_at"


def upgrade() -> None:
    indexes = sa_inspect(op.get_bind()).get_indexes("notifications")
    if any(tuple(i.get("column_names") or ()) == ("created_at",) for i in indexes):
        return
    op.create_index(_NAME, "notifications", ["created_at"])


def downgrade() -> None:
    names = {i["name"] for i in sa_inspect(op.get_bind()).get_indexes("notifications")}
    if _NAME in names:
        op.drop_index(_NAME, table_name="notifications")
