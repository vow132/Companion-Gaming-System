"""公开新单广播（2026-11-29 重构）。

旧实现：每发一张公开单，给每个在线打手各写一行 ``notifications``，行数 =
订单数 × 在线打手数，用户量上来后是写入与存储的头号放大器。

新实现：一张公开单只写一行 ``order_broadcasts``；通知中心按「看的人是谁」
动态筛选（打手身份、接单权限、发单人黑名单、商品资格、王牌规格、通知偏好），
以虚拟通知（负数 ID）并入列表。已读状态稀疏存储：单条已读写一行
``order_broadcast_reads``，「全部已读」只更新用户的 ``broadcast_read_cursor``。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OrderBroadcast(Base):
    __tablename__ = "order_broadcasts"
    __table_args__ = (Index("ix_order_broadcasts_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    publisher_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 平台商品单：只对勾选了该商品的打手可见；requires_ace = 规格要求王牌
    product_id: Mapped[int | None] = mapped_column(nullable=True)
    requires_ace: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default="0"
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class OrderBroadcastRead(Base):
    __tablename__ = "order_broadcast_reads"
    __table_args__ = (
        UniqueConstraint("user_id", "broadcast_id", name="uq_order_broadcast_reads_user_broadcast"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    broadcast_id: Mapped[int] = mapped_column(
        ForeignKey("order_broadcasts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    read_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
