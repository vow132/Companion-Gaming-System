"""全局服务费设置（单行读取，缺失时以 0 费率创建）。"""

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.singleton_rows import get_or_create_singleton
from app.models.service_fee import ServiceFeeSetting

__all__ = ["get_or_create_service_fee_setting", "get_global_service_fee_rate"]


async def get_or_create_service_fee_setting(db: AsyncSession) -> ServiceFeeSetting:
    """读取全局服务费设置（单行，id=1）；缺失时以 0 费率创建。"""
    return await get_or_create_singleton(
        db, ServiceFeeSetting, {"service_fee_rate": Decimal("0.00")}
    )


async def get_global_service_fee_rate(db: AsyncSession) -> Decimal:
    """当前全局服务费费率（百分数，如 8.00 表示 8%）。"""
    setting = await get_or_create_service_fee_setting(db)
    return Decimal(str(setting.service_fee_rate))
