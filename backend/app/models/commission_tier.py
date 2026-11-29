"""打手分成档位：按近期结算单数（可要求王牌等级）给出平台服务费费率。"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base


class CommissionTier(Base):
    __tablename__ = "commission_tiers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    # 统计窗口内已结算的单数下限（含）
    min_settled_orders: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # 仅王牌打手可用
    require_ace: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    # 平台服务费费率（百分数，6.00 = 6%）
    fee_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(), nullable=False, default=func.now(), server_default=func.now()
    )
