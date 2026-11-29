"""打手分成档位（2026-11-29）。

口径
----
- 后台开启「分成档位」后，**按全局费率收费**的订单（``orders.service_fee_source
  = GLOBAL``）在结算时改用打手所在档位的费率；发布人逐单自定义 / 关闭服务费
  的订单、开启前的历史订单（来源为 NULL）一律按订单原费率，不套档位。
- 档位按「统计窗口内已结算的单数」划分（窗口 0 = 累计），可额外要求王牌等级。
  打手同时满足多个档位时取门槛最高的那个（同门槛取费率低的）。
- 档位在**结算时**判定：打手接单后冲上新档位，这一单就按新档位结算。
  「审核通过后按到账时效结算」的订单在审核时锁定金额，按审核时的档位。
- 管理员显式填写的打款金额（部分到账）本来就不再计服务费，不受档位影响。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.commission_tier import CommissionTier
from app.models.order import ClaimLifecycleStatus, OrderClaim
from app.models.product import BoosterLevel
from app.models.user import User

FEE_SOURCE_GLOBAL = "GLOBAL"
FEE_SOURCE_CUSTOM = "CUSTOM"
FEE_SOURCE_OFF = "OFF"
_CENT = Decimal("0.01")


def _is_ace(user: User | None) -> bool:
    return bool(user) and (user.booster_level or BoosterLevel.NORMAL.value) == BoosterLevel.ACE.value


async def list_tiers(db: AsyncSession, *, active_only: bool = False) -> list[CommissionTier]:
    query = select(CommissionTier).order_by(
        CommissionTier.min_settled_orders.asc(), CommissionTier.fee_rate.desc(), CommissionTier.id.asc()
    )
    if active_only:
        query = query.where(CommissionTier.is_active.is_(True))
    return list((await db.execute(query)).scalars().all())


async def replace_tiers(db: AsyncSession, tiers: list[dict]) -> list[CommissionTier]:
    """整表替换（档位一般只有几条，后台整体保存）。"""
    await db.execute(delete(CommissionTier))
    for item in tiers:
        db.add(
            CommissionTier(
                name=item["name"].strip(),
                min_settled_orders=int(item["min_settled_orders"]),
                require_ace=bool(item.get("require_ace", False)),
                fee_rate=Decimal(str(item["fee_rate"])).quantize(_CENT, rounding=ROUND_HALF_UP),
                is_active=bool(item.get("is_active", True)),
            )
        )
    await db.flush()
    return await list_tiers(db)


async def settled_count(db: AsyncSession, booster_id: int, window_days: int) -> int:
    conditions = [
        OrderClaim.booster_id == booster_id,
        OrderClaim.status == ClaimLifecycleStatus.SETTLED,
    ]
    if window_days and window_days > 0:
        since = datetime.now(timezone.utc) - timedelta(days=int(window_days))
        conditions.append(OrderClaim.settled_at >= since.replace(tzinfo=None))
    return int((await db.execute(select(func.count(OrderClaim.id)).where(*conditions))).scalar() or 0)


def pick_tier(tiers: list[CommissionTier], settled: int, is_ace: bool) -> CommissionTier | None:
    eligible = [
        tier
        for tier in tiers
        if tier.is_active and settled >= tier.min_settled_orders and (is_ace or not tier.require_ace)
    ]
    if not eligible:
        return None
    return max(eligible, key=lambda tier: (tier.min_settled_orders, -tier.fee_rate, -tier.id))


async def _setting(db: AsyncSession):
    from app.services import service_fee_service

    return await service_fee_service.get_or_create_service_fee_setting(db)


async def booster_fee_rate(db: AsyncSession, order, booster_id: int) -> Decimal | None:
    """结算该打手时应使用的费率（百分数）；None = 按订单原费率。"""
    if getattr(order, "service_fee_source", None) != FEE_SOURCE_GLOBAL:
        return None
    setting = await _setting(db)
    if not setting.tiers_enabled:
        return None
    tiers = await list_tiers(db, active_only=True)
    if not tiers:
        return None
    booster = await db.get(User, booster_id)
    settled = await settled_count(db, booster_id, setting.tier_window_days)
    tier = pick_tier(tiers, settled, _is_ace(booster))
    return Decimal(str(tier.fee_rate)) if tier is not None else None


@dataclass
class TierStatus:
    enabled: bool
    window_days: int
    settled_count: int
    global_rate: Decimal
    current_name: str | None
    current_rate: Decimal
    next_name: str | None
    next_rate: Decimal | None
    next_min_settled: int | None
    tiers: list[CommissionTier]


async def booster_status(db: AsyncSession, user: User) -> TierStatus:
    """打手视角：当前档位、费率、距离下一档还差多少单。"""
    setting = await _setting(db)
    global_rate = Decimal(str(setting.service_fee_rate))
    tiers = await list_tiers(db, active_only=True)
    window = int(setting.tier_window_days or 0)
    settled = await settled_count(db, user.id, window)
    is_ace = _is_ace(user)
    current = pick_tier(tiers, settled, is_ace) if setting.tiers_enabled else None
    reachable = [
        tier
        for tier in tiers
        if (is_ace or not tier.require_ace)
        and tier.min_settled_orders > settled
        and Decimal(str(tier.fee_rate)) < Decimal(str(current.fee_rate if current else global_rate))
    ]
    upcoming = min(reachable, key=lambda tier: tier.min_settled_orders) if setting.tiers_enabled and reachable else None
    return TierStatus(
        enabled=bool(setting.tiers_enabled),
        window_days=window,
        settled_count=settled,
        global_rate=global_rate,
        current_name=current.name if current else None,
        current_rate=Decimal(str(current.fee_rate)) if current else global_rate,
        next_name=upcoming.name if upcoming else None,
        next_rate=Decimal(str(upcoming.fee_rate)) if upcoming else None,
        next_min_settled=upcoming.min_settled_orders if upcoming else None,
        tiers=tiers,
    )
