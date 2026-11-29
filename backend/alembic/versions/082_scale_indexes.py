"""扩展性索引：清理任务与常用过滤

- notifications(type, created_at)：过期新单广播清理按 type + created_at 范围删除，
  原先只有 type 单列索引，而 SYSTEM_ANNOUNCEMENT 占绝大多数行，等于全表扫。
- user_sessions(expires_at)、user_sessions(revoked_at)：过期/撤销会话清理。
- orders(user_id, product_id, created_at)：商品每日限购计数。

Revision ID: 082_scale_indexes
Revises: 081_boss_side_catalog
"""

from collections.abc import Sequence

from alembic import op

revision: str = "082_scale_indexes"
down_revision: str | None = "081_boss_side_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_notifications_type_created", "notifications", ["type", "created_at"]
    )
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])
    op.create_index("ix_user_sessions_revoked_at", "user_sessions", ["revoked_at"])
    op.create_index(
        "ix_orders_user_product_created", "orders", ["user_id", "product_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_orders_user_product_created", table_name="orders")
    op.drop_index("ix_user_sessions_revoked_at", table_name="user_sessions")
    op.drop_index("ix_user_sessions_expires_at", table_name="user_sessions")
    op.drop_index("ix_notifications_type_created", table_name="notifications")
