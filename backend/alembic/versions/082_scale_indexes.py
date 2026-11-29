"""扩展性索引：会话清理与商品限购

- user_sessions(expires_at)、user_sessions(revoked_at)：过期/撤销会话清理。
- orders(user_id, product_id, created_at)：商品每日限购计数。

（notifications(type, created_at) 已由 051 建立，这里不重复。）
按列集合判重，已有等价索引时跳过，保证在任何历史状态的库上都可重复执行。

Revision ID: 082_scale_indexes
Revises: 081_boss_side_catalog
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import inspect as sa_inspect

revision: str = "082_scale_indexes"
down_revision: str | None = "081_boss_side_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    ("ix_user_sessions_expires_at", "user_sessions", ("expires_at",)),
    ("ix_user_sessions_revoked_at", "user_sessions", ("revoked_at",)),
    ("ix_orders_user_product_created", "orders", ("user_id", "product_id", "created_at")),
)


def _existing(table: str) -> tuple[set[str], set[tuple[str, ...]]]:
    indexes = sa_inspect(op.get_bind()).get_indexes(table)
    return (
        {index["name"] for index in indexes},
        {tuple(index.get("column_names") or ()) for index in indexes},
    )


def upgrade() -> None:
    for name, table, columns in _INDEXES:
        names, column_sets = _existing(table)
        if name in names or columns in column_sets:
            continue
        op.create_index(name, table, list(columns))


def downgrade() -> None:
    for name, table, _columns in reversed(_INDEXES):
        names, _ = _existing(table)
        if name in names:
            op.drop_index(name, table_name=table)
