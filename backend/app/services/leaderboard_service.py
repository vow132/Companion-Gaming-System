"""打手排行榜：按周期内“已接单金额”排序。

口径（2026-11-02 老板确认）：
- 接手即计入，不要求已经提交结单/完成；
- 订单取消后从榜单金额中扣除（取消名额/取消订单都不计）；
- 日榜按北京时间自然日、周榜按北京时间周一 00:00 起算、总榜不限时间；
- 只展示前 30 名，并返回当前用户自己的名次与距上一名的金额差。
"""

from datetime import datetime, time, timedelta, timezone
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ttl_cache
from app.core.product_time import PRODUCT_TIMEZONE, product_local_date
from app.models.order import (
    ClaimLifecycleStatus,
    Order,
    OrderClaim,
    OrderStatus,
)
from app.models.user import User, UserRole
from app.schemas.leaderboard import (
    LeaderboardEntry,
    LeaderboardMe,
    LeaderboardResponse,
)
from app.services.profile_visibility import public_profile_ids

LeaderboardPeriod = Literal["day", "week", "all"]

TOP_LIMIT = 30


def _period_start_utc(period: LeaderboardPeriod, now: datetime) -> datetime | None:
    """周期起点（naive UTC）；总榜返回 None。"""
    local_today = product_local_date(now)
    if period == "day":
        local_start = local_today
    elif period == "week":
        local_start = local_today - timedelta(days=local_today.weekday())
    else:
        return None

    local_midnight = datetime.combine(local_start, time.min, tzinfo=PRODUCT_TIMEZONE)
    return local_midnight.astimezone(timezone.utc).replace(tzinfo=None)


class LeaderboardService:
    """按接单金额聚合排行榜。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_leaderboard(
        self,
        current_user: User,
        period: LeaderboardPeriod = "day",
        *,
        visibility_db: AsyncSession | None = None,
    ) -> LeaderboardResponse:
        start_utc = _period_start_utc(period, datetime.now(timezone.utc))

        amount_expr = func.coalesce(func.sum(Order.price), 0)
        query = (
            select(
                OrderClaim.booster_id.label("user_id"),
                User.username.label("username"),
                User.avatar_url.label("avatar_url"),
                amount_expr.label("amount"),
                func.min(OrderClaim.created_at).label("first_claim_at"),
            )
            .select_from(OrderClaim)
            .join(Order, OrderClaim.order_id == Order.id)
            .join(User, OrderClaim.booster_id == User.id)
            # 取消的名额/取消的订单都不计入；接单后取消会自动扣回。
            .where(OrderClaim.status != ClaimLifecycleStatus.CANCELLED)
            .where(Order.status != OrderStatus.CANCELLED)
            .where(User.role != UserRole.ADMIN)
            .group_by(OrderClaim.booster_id, User.username, User.avatar_url)
            .having(amount_expr > 0)
        )
        if start_utc is not None:
            query = query.where(OrderClaim.created_at >= start_utc)
        first_claim_expr = func.min(OrderClaim.created_at)
        bounded_query = query.order_by(
            amount_expr.desc(), first_claim_expr.asc(), OrderClaim.booster_id.asc()
        ).limit(500)

        async def _compute() -> list:
            rows = (await self.db.execute(bounded_query)).all()
            return sorted(
                rows,
                key=lambda row: (
                    -float(row.amount or 0),
                    row.first_claim_at or datetime.min,
                    row.user_id,
                ),
            )

        # 全站排名对所有人相同，只有「我的名次」因人而异：聚合结果短时缓存，
        # 不再每个请求都对订单/名额全表做 GROUP BY。
        ranked = await ttl_cache.get_or_compute(f"booster_leaderboard:{period}", _compute, shared=True)
        # Recheck after the shared cache: privacy changes must take effect immediately.
        visible_ids = await public_profile_ids(visibility_db or self.db, [row.user_id for row in ranked])
        public_ranked = [row for row in ranked if row.user_id in visible_ids]

        items = [
            LeaderboardEntry(
                rank=index + 1,
                user_id=row.user_id,
                username=row.username,
                avatar_url=row.avatar_url,
                amount=round(float(row.amount or 0), 2),
            )
            for index, row in enumerate(public_ranked[:TOP_LIMIT])
        ]

        me = LeaderboardMe()
        # Own statistics remain private; visible users share the displayed ranks.
        me_ranked = [row for row in ranked if row.user_id in visible_ids or row.user_id == current_user.id]
        found_me = False
        for index, row in enumerate(me_ranked):
            if row.user_id != current_user.id:
                continue
            found_me = True
            my_amount = round(float(row.amount or 0), 2)
            gap = None
            if index > 0:
                previous_amount = round(float(me_ranked[index - 1].amount or 0), 2)
                gap = round(max(previous_amount - my_amount, 0.0), 2)
            me = LeaderboardMe(
                rank=index + 1,
                amount=my_amount,
                gap_to_previous=gap,
            )
            break

        if not found_me and current_user.role != UserRole.ADMIN:
            my_query = (
                select(func.coalesce(func.sum(Order.price), 0))
                .select_from(OrderClaim)
                .join(Order, OrderClaim.order_id == Order.id)
                .where(
                    OrderClaim.booster_id == current_user.id,
                    OrderClaim.status != ClaimLifecycleStatus.CANCELLED,
                    Order.status != OrderStatus.CANCELLED,
                )
            )
            if start_utc is not None:
                my_query = my_query.where(OrderClaim.created_at >= start_utc)
            my_total = round(float((await self.db.scalar(my_query)) or 0), 2)
            if my_total > 0:
                gap = None
                if public_ranked:
                    tail_amount = round(float(public_ranked[-1].amount or 0), 2)
                    gap = round(max(tail_amount - my_total, 0.0), 2)
                me = LeaderboardMe(rank=None, amount=my_total, gap_to_previous=gap)

        return LeaderboardResponse(period=period, items=items, me=me)


def get_leaderboard_service(db: AsyncSession) -> LeaderboardService:
    return LeaderboardService(db)
