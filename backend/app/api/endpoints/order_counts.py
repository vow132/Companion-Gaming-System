"""Publisher order badges, using the same semantics as the published list."""

from fastapi import APIRouter
from sqlalchemy import and_, case, exists, func, or_, select

from app.api.deps import CurrentUser, DatabaseSession
from app.api.rate_limit import enforce_user_limit
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale

router = APIRouter()


@router.get("/my-counts", response_model=dict[str, int], summary="我的发单状态数量")
async def my_order_counts(current_user: CurrentUser, db: DatabaseSession) -> dict[str, int]:
    await enforce_user_limit(current_user.id, "my_order_counts", 30, 60, code="orders_rate_limited")
    needs_review = exists(select(OrderClaim.id).where(
        OrderClaim.order_id == Order.id,
        OrderClaim.status == ClaimLifecycleStatus.DELIVERED,
        OrderClaim.settlement_paused.is_(False),
        OrderClaim.dispute_pending.is_(False),
        OrderClaim.approved_at.is_(None),
    ))
    badge_status = case(
        (or_(Order.status == OrderStatus.DELIVERED, and_(Order.status == OrderStatus.LOCKED, needs_review)), "DELIVERED"),
        else_=Order.status,
    )
    pending_after_sale = exists(select(OrderAfterSale.id).where(
        OrderAfterSale.order_id == Order.id,
        OrderAfterSale.status == AfterSaleStatus.PENDING,
    ))
    rows = (await db.execute(select(
        badge_status.label("badge_status"), func.count(Order.id),
        func.sum(case((pending_after_sale, 1), else_=0)),
    ).where(Order.user_id == current_user.id).group_by("badge_status"))).all()
    counts = dict.fromkeys(("PENDING", "LOCKED", "DELIVERED", "COMPLETED", "AFTER_SALE"), 0)
    for badge, count, after_sales in rows:
        if badge in counts:
            counts[badge] = int(count)
        counts["AFTER_SALE"] += int(after_sales or 0)
    return counts
