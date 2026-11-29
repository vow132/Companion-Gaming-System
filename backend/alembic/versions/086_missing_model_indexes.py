"""补齐模型声明了、但历史迁移从未创建的索引

测试库由模型 create_all 建表，所以测试一直有这些索引；生产库按迁移建表，
一直缺失：
- order_claims(status)：自动结算调度每 10 分钟按 status='DELIVERED' 扫描，
  缺索引时是全表扫描，名额表越大越慢；
- orders(claim_status)、orders(is_archived)：大厅可抢订单过滤条件。
另加 orders(status, claim_status, is_archived) 复合索引，覆盖大厅「可抢订单」
快照查询的等值前缀。全部按列集合判重，可在任何历史状态的库上重复执行。

Revision ID: 086_missing_model_indexes
Revises: 085_order_broadcasts
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import inspect as sa_inspect

revision: str = "086_missing_model_indexes"
down_revision: str | None = "085_order_broadcasts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    ("ix_order_claims_status", "order_claims", ("status",)),
    ("ix_orders_claim_status", "orders", ("claim_status",)),
    ("ix_orders_is_archived", "orders", ("is_archived",)),
    ("ix_orders_hall_open", "orders", ("status", "claim_status", "is_archived")),
)


def _existing(table: str):
    indexes = sa_inspect(op.get_bind()).get_indexes(table)
    return {i["name"] for i in indexes}, {tuple(i.get("column_names") or ()) for i in indexes}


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
