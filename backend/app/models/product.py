"""
Platform product catalog models (老板端，2026-11-29).

平台统一商品：管理员上架商品与规格（SKU），打手勾选自己可接的商品，
老板按规格下单。与打手个人服务卡（BoosterService）并存。

- ``ProductCategory``：分类（PC 大神 / 手游大神 …）
- ``Product``：商品（封面、详情、已售、每日限购）
- ``ProductSku``：规格（普通打手 / 王牌打手 …），各自定价，可要求打手等级
- ``BoosterProduct``：打手可接商品（多对多）
"""

from datetime import datetime
from decimal import Decimal
from enum import Enum as PyEnum
from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.game import Game
    from app.models.user import User


class BoosterLevel(str, PyEnum):
    """打手等级。规格可要求最低等级：ACE 规格只有王牌打手能接。"""

    NORMAL = "NORMAL"   # 普通打手
    ACE = "ACE"         # 王牌打手


BOOSTER_LEVEL_RANK: dict[str, int] = {
    BoosterLevel.NORMAL.value: 0,
    BoosterLevel.ACE.value: 1,
}


def level_satisfies(booster_level: str | None, required_level: str | None) -> bool:
    """打手等级是否满足规格要求；规格未要求等级时任何打手都满足。"""
    if not required_level:
        return True
    return BOOSTER_LEVEL_RANK.get(booster_level or BoosterLevel.NORMAL.value, 0) >= (
        BOOSTER_LEVEL_RANK.get(required_level, 0)
    )


class ProductCategory(TimestampMixin, Base):
    """商品分类。"""

    __tablename__ = "product_categories"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    icon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    game_id: Mapped[int | None] = mapped_column(
        ForeignKey("games.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sort_order: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    is_active: Mapped[bool] = mapped_column(
        default=True, server_default="1", nullable=False, index=True
    )


class Product(TimestampMixin, Base):
    """平台商品。价格由规格决定；``min_price`` 不落库，由规格实时计算。"""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    game_id: Mapped[int | None] = mapped_column(
        ForeignKey("games.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    subtitle: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 封面图 URL 列表，第一张作为列表封面
    cover_images: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # 服务详情（HTML，写入前经 html_sanitizer 清洗）
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # 已售：订单完成时 +1；管理员可设置初始值
    sold_count: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    # 每个老板每天最多下单次数；NULL 表示不限
    daily_limit: Mapped[int | None] = mapped_column(nullable=True)
    is_featured: Mapped[bool] = mapped_column(
        default=False, server_default="0", nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(
        default=True, server_default="1", nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)

    category: Mapped["ProductCategory | None"] = relationship(lazy="joined")
    game: Mapped["Game | None"] = relationship(lazy="joined")
    skus: Mapped[list["ProductSku"]] = relationship(
        back_populates="product",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="(ProductSku.sort_order, ProductSku.id)",
    )


class ProductSku(TimestampMixin, Base):
    """商品规格。"""

    __tablename__ = "product_skus"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(precision=10, scale=2), nullable=False)
    # 要求的最低打手等级（BoosterLevel 值）；NULL 表示不限
    required_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="1", nullable=False)
    sort_order: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)

    product: Mapped["Product"] = relationship(back_populates="skus")


class BoosterProduct(Base):
    """打手可接的平台商品。"""

    __tablename__ = "booster_products"
    __table_args__ = (
        UniqueConstraint("booster_id", "product_id", name="uq_booster_products_booster_product"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    booster_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        default=func.now(), server_default=func.now(), nullable=False
    )

    booster: Mapped["User"] = relationship(lazy="noload")
    product: Mapped["Product"] = relationship(lazy="noload")
