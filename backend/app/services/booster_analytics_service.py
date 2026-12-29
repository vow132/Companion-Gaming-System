"""Personal claim cohorts and posted earnings, evaluated in UTC+8 calendar days."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import case, exists, func, select

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim
from app.models.order_after_sale import OrderAfterSale
from app.models.platform_income import PlatformIncome
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType as Tx
from app.services.work_availability_service import PROFILE_TIMEZONE


def analytics_window(period: Literal["7d", "30d", "month"], now: datetime | None = None):
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    local = now.astimezone(PROFILE_TIMEZONE)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight.replace(day=1) if period == "month" else midnight - timedelta(days=6 if period == "7d" else 29)
    return start.astimezone(UTC).replace(tzinfo=None), now.astimezone(UTC).replace(tzinfo=None), start.date(), local.date()


def money(value) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


async def my_analytics(db, user_id: int, period: Literal["7d", "30d", "month"], *, now: datetime | None = None) -> dict:
    start, end, start_day, end_day = analytics_window(period, now)
    after_sale = exists(select(OrderAfterSale.id).where(
        OrderAfterSale.order_id == OrderClaim.order_id, OrderAfterSale.booster_id == user_id,
    ))
    cohort = (await db.execute(select(
        func.count(OrderClaim.id),
        func.sum(case((OrderClaim.status == ClaimLifecycleStatus.SETTLED, 1), else_=0)),
        func.sum(case((OrderClaim.status == ClaimLifecycleStatus.CANCELLED, 1), else_=0)),
        func.sum(case((after_sale, 1), else_=0)),
        func.avg(Order.price),
    ).join(Order, Order.id == OrderClaim.order_id).where(
        OrderClaim.booster_id == user_id, OrderClaim.created_at >= start, OrderClaim.created_at <= end,
    ))).one()
    count, completed, cancelled, after_sales, average = cohort
    count, completed, cancelled, after_sales = (int(item or 0) for item in (count, completed, cancelled, after_sales))

    # Independent aggregations avoid multiplying ledger rows by claims or tips.
    earnings = (await db.execute(select(WalletTransaction.type, func.sum(WalletTransaction.amount))
        .join(Wallet, Wallet.id == WalletTransaction.wallet_id).where(
            Wallet.user_id == user_id, WalletTransaction.created_at >= start, WalletTransaction.created_at <= end,
            WalletTransaction.type.in_((Tx.ORDER_INCOME, Tx.TIP_INCOME, Tx.AFTERSALE_DEDUCTION,
                                       Tx.AFTERSALE_DEPOSIT_DEDUCTION, Tx.CANCEL_COMPENSATION_DEDUCT, Tx.COMPENSATION_DEDUCT)),
        ).group_by(WalletTransaction.type))).all()
    amounts = {kind: Decimal(amount or 0) for kind, amount in earnings}
    income = amounts.get(Tx.ORDER_INCOME, Decimal(0))
    tips = amounts.get(Tx.TIP_INCOME, Decimal(0))
    deductions = sum((amounts.get(kind, Decimal(0)) for kind in
        (Tx.AFTERSALE_DEDUCTION, Tx.AFTERSALE_DEPOSIT_DEDUCTION, Tx.CANCEL_COMPENSATION_DEDUCT, Tx.COMPENSATION_DEDUCT)), Decimal(0))
    from app.services.platform_income_service import SOURCE_AFTERSALE_FEE_REFUND, SOURCE_SERVICE_FEE

    fee_rows = (await db.execute(select(PlatformIncome.source, func.count(PlatformIncome.id), func.sum(PlatformIncome.amount))
        .where(
            PlatformIncome.booster_id == user_id,
            PlatformIncome.source.in_((SOURCE_SERVICE_FEE, SOURCE_AFTERSALE_FEE_REFUND)),
            PlatformIncome.created_at >= start,
            PlatformIncome.created_at <= end,
        )
        .group_by(PlatformIncome.source))).all()
    fees = sum((Decimal(amount or 0) for _, _, amount in fee_rows), Decimal(0))
    rate = lambda total: round(total * 100 / count, 2) if count else 0.0
    return {
        "period": period, "start_date": start_day.isoformat(), "end_date": end_day.isoformat(), "timezone": "UTC+8",
        "accepted_count": count, "completed_count": completed, "cancelled_count": cancelled, "after_sale_count": after_sales,
        "completion_rate": rate(completed), "cancellation_rate": rate(cancelled), "after_sale_rate": rate(after_sales),
        "average_order_price": money(average), "order_income": money(income), "tip_income": money(tips),
        "deductions": money(-deductions), "net_income": money(income + tips + deductions), "service_fee": money(fees),
        "service_fee_details": [{"source": source, "count": int(total), "amount": money(amount)} for source, total, amount in fee_rows],
    }
