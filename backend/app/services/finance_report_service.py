"""财务报表：打手收入月报、后台对账汇总（2026-11-29）。

全部从资金流水（wallet_transactions）和平台收入（platform_income）聚合，
不另建账；历史发生额与当前钱包余额快照分别统计。时间按北京时间（+08:00）划分自然日 /
自然月，与看板其他统计口径相同。
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.product_time import PRODUCT_TIMEZONE, product_local_date
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim
from app.models.platform_income import PlatformIncome
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction
from app.models.wallet import WalletTransactionType as T
from app.models.withdrawal import WithdrawalRequest, WithdrawalStatus

_ZERO = Decimal("0.00")

# 扣到打手头上的钱（炸单赔偿、取消赔偿、售后扣划）
DEDUCTION_TYPES = (
    T.COMPENSATION_DEDUCT,
    T.CANCEL_COMPENSATION_DEDUCT,
    T.AFTERSALE_DEDUCTION,
    T.AFTERSALE_DEPOSIT_DEDUCTION,
)

# 对账汇总的列：(key, 中文列名, 流水类型)；金额统一取绝对值，方向由列名表达
SUMMARY_COLUMNS: list[tuple[str, str, tuple]] = [
    ("recharge", "充值到账", (T.RECHARGE,)),
    ("recharge_reversal", "充值冲正", (T.RECHARGE_REVERSAL,)),
    ("escrow_hold", "发单托管", (T.ESCROW_HOLD,)),
    ("escrow_release", "托管退回", (T.ESCROW_RELEASE,)),
    ("coupon_subsidy", "优惠券补贴", (T.COUPON_SUBSIDY,)),
    ("coupon_reversal", "补贴收回", (T.COUPON_SUBSIDY_REVERSAL,)),
    ("booster_income", "打手结算收入", (T.ORDER_INCOME,)),
    ("service_fee", "服务费结转", (T.SERVICE_FEE_SETTLE,)),
    ("withdraw_request", "提现申请", (T.WITHDRAWAL_FREEZE,)),
    ("withdraw_reject", "提现驳回", (T.WITHDRAWAL_REFUND,)),
    ("withdraw_gross", "已打款申请毛额", (T.WITHDRAWAL_PAID,)),
    ("withdraw_fee", "已打款提现手续费", (T.WITHDRAWAL_PAID,)),
    ("withdraw_paid", "渠道实付净额", (T.WITHDRAWAL_PAID,)),
    ("admin_deposit_in", "人工增加保证金", (T.ADMIN_DEPOSIT_IN,)),
    ("admin_deposit_out", "人工扣减保证金", (T.ADMIN_DEPOSIT_OUT,)),
    ("compensation", "赔偿与扣划", DEDUCTION_TYPES),
    ("deposit_in", "保证金转入", (T.DEPOSIT_TRANSFER_IN,)),
    ("deposit_out", "保证金转出", (T.DEPOSIT_TRANSFER_OUT,)),
]


def _local_expr(column):
    """库里存 naive UTC；按 +08:00 换算后再取日期 / 月份（不依赖 MySQL 时区表）。"""
    return func.convert_tz(column, "+00:00", "+08:00")


def _period_expr(column, granularity: str):
    fmt = "%Y-%m" if granularity == "month" else "%Y-%m-%d"
    return func.date_format(_local_expr(column), fmt)


def _utc_bounds(start: date, end_inclusive: date) -> tuple[datetime, datetime]:
    start_local = datetime.combine(start, time.min, tzinfo=PRODUCT_TIMEZONE)
    end_local = datetime.combine(end_inclusive + timedelta(days=1), time.min, tzinfo=PRODUCT_TIMEZONE)
    return (
        start_local.astimezone(timezone.utc).replace(tzinfo=None),
        end_local.astimezone(timezone.utc).replace(tzinfo=None),
    )


def _months_back(months: int) -> date:
    today = product_local_date(datetime.now(timezone.utc))
    year, month = today.year, today.month - (months - 1)
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


def _dec(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


# ── 打手收入月报 ─────────────────────────────────────────────────────────


async def booster_monthly(db: AsyncSession, user_id: int, months: int = 6) -> list[dict]:
    """最近 ``months`` 个北京自然月（含本月）的收入明细，按月倒序。"""
    months = max(1, min(int(months), 24))
    first = _months_back(months)
    start, end = _utc_bounds(first, product_local_date(datetime.now(timezone.utc)))
    wallet_id = (await db.execute(select(Wallet.id).where(Wallet.user_id == user_id))).scalar()

    rows: dict[str, dict] = {}
    cursor = first
    for _ in range(months):
        key = cursor.strftime("%Y-%m")
        rows[key] = {
            "month": key, "settled_orders": 0, "income": _ZERO, "service_fee": _ZERO,
            "deductions": _ZERO, "withdrawn": _ZERO,
        }
        cursor = date(cursor.year + (cursor.month // 12), cursor.month % 12 + 1, 1)

    if wallet_id is not None:
        period = _period_expr(WalletTransaction.created_at, "month")
        result = await db.execute(
            select(
                period.label("p"),
                func.sum(case((WalletTransaction.type == T.ORDER_INCOME, WalletTransaction.amount), else_=0)),
                func.sum(case((WalletTransaction.type.in_(DEDUCTION_TYPES), func.abs(WalletTransaction.amount)), else_=0)),
                func.sum(case((WalletTransaction.type == T.WITHDRAWAL_PAID, func.coalesce(func.nullif(WithdrawalRequest.net_amount, 0), func.abs(WalletTransaction.amount))), else_=0)),
            )
            .outerjoin(WithdrawalRequest, WithdrawalRequest.id == WalletTransaction.withdrawal_id)
            .where(
                WalletTransaction.wallet_id == wallet_id,
                WalletTransaction.created_at >= start,
                WalletTransaction.created_at < end,
            )
            .group_by("p")
        )
        for key, income, deductions, withdrawn in result.all():
            if key in rows:
                rows[key].update(income=_dec(income), deductions=_dec(deductions), withdrawn=_dec(withdrawn))

    fee_period = _period_expr(PlatformIncome.created_at, "month")
    for key, fee in (
        await db.execute(
            select(fee_period.label("p"), func.sum(PlatformIncome.amount))
            .where(
                PlatformIncome.booster_id == user_id,
                PlatformIncome.source.in_(("SERVICE_FEE", "AFTERSALE_FEE_REFUND")),
                PlatformIncome.created_at >= start,
                PlatformIncome.created_at < end,
            )
            .group_by("p")
        )
    ).all():
        if key in rows:
            rows[key]["service_fee"] = _dec(fee)

    claim_period = _period_expr(OrderClaim.settled_at, "month")
    for key, count in (
        await db.execute(
            select(claim_period.label("p"), func.count(OrderClaim.id))
            .where(
                OrderClaim.booster_id == user_id,
                OrderClaim.status == ClaimLifecycleStatus.SETTLED,
                OrderClaim.settled_at >= start,
                OrderClaim.settled_at < end,
            )
            .group_by("p")
        )
    ).all():
        if key in rows:
            rows[key]["settled_orders"] = int(count or 0)

    for row in rows.values():
        row["net"] = row["income"] - row["deductions"]
    return sorted(rows.values(), key=lambda item: item["month"], reverse=True)


def booster_month_candidates(month: str):
    """Exact financial cohort, including former boosters with historical income."""
    from app.services.platform_income_service import month_bounds

    start, end = month_bounds(month)
    past_earnings = aliased(WalletTransaction)
    earned_before = select(past_earnings.id).where(
        past_earnings.wallet_id == Wallet.id, past_earnings.type == T.ORDER_INCOME,
    ).correlate(Wallet).exists()
    return select(User.id).join(Wallet, Wallet.user_id == User.id).join(
        WalletTransaction, WalletTransaction.wallet_id == Wallet.id,
    ).where((User.role == UserRole.BOOSTER) | User.id.in_(select(OrderClaim.booster_id)) | earned_before,
            WalletTransaction.created_at >= start, WalletTransaction.created_at < end).distinct().correlate(None)


async def boosters_for_month(db: AsyncSession, month: str) -> list[dict]:
    """后台：某个北京自然月每位打手的收入汇总（有任何流水的打手才列出）。"""
    from app.services.platform_income_service import month_bounds

    start, end = month_bounds(month)
    income = func.sum(case((WalletTransaction.type == T.ORDER_INCOME, WalletTransaction.amount), else_=0))
    deductions = func.sum(
        case((WalletTransaction.type.in_(DEDUCTION_TYPES), func.abs(WalletTransaction.amount)), else_=0)
    )
    withdrawn = func.sum(
        case((WalletTransaction.type == T.WITHDRAWAL_PAID, func.coalesce(func.nullif(WithdrawalRequest.net_amount, 0), func.abs(WalletTransaction.amount))), else_=0)
    )
    result = await db.execute(
        select(User.id, User.username, User.booster_level, income, deductions, withdrawn)
        .join(Wallet, Wallet.user_id == User.id)
        .join(WalletTransaction, WalletTransaction.wallet_id == Wallet.id)
        .outerjoin(WithdrawalRequest, WithdrawalRequest.id == WalletTransaction.withdrawal_id)
        .where(
            User.id.in_(booster_month_candidates(month)),
            WalletTransaction.created_at >= start,
            WalletTransaction.created_at < end,
        )
        .group_by(User.id, User.username, User.booster_level)
    )
    rows = {
        uid: {
            "user_id": uid, "username": name, "booster_level": level or "NORMAL", "settled_orders": 0,
            "income": _dec(inc), "service_fee": _ZERO, "deductions": _dec(ded), "withdrawn": _dec(wd),
        }
        for uid, name, level, inc, ded, wd in result.all()
    }
    if rows:
        for uid, fee in (
            await db.execute(
                select(PlatformIncome.booster_id, func.sum(PlatformIncome.amount))
                .where(
                    PlatformIncome.booster_id.in_(list(rows)),
                    PlatformIncome.source.in_(("SERVICE_FEE", "AFTERSALE_FEE_REFUND")),
                    PlatformIncome.created_at >= start,
                    PlatformIncome.created_at < end,
                )
                .group_by(PlatformIncome.booster_id)
            )
        ).all():
            rows[uid]["service_fee"] = _dec(fee)
        for uid, count in (
            await db.execute(
                select(OrderClaim.booster_id, func.count(OrderClaim.id))
                .where(
                    OrderClaim.booster_id.in_(list(rows)),
                    OrderClaim.status == ClaimLifecycleStatus.SETTLED,
                    OrderClaim.settled_at >= start,
                    OrderClaim.settled_at < end,
                )
                .group_by(OrderClaim.booster_id)
            )
        ).all():
            rows[uid]["settled_orders"] = int(count or 0)
    for row in rows.values():
        row["net"] = row["income"] - row["deductions"]
    return sorted(rows.values(), key=lambda item: (item["income"], item["settled_orders"]), reverse=True)


# ── 后台对账汇总 ─────────────────────────────────────────────────────────


async def platform_summary(
    db: AsyncSession, *, start: date, end: date, granularity: str = "day"
) -> dict:
    """按历史账本汇总；快照不受所选历史期间约束。

    快照的钱包余额按查询时非管理员账户汇总，待处理提现覆盖所有未完成申请。

    历史流水不按用户当前角色过滤。明确标记为不托管的管理员模拟订单
    不进入订单收支统计；无订单流水、未标记的存量流水仍按真实账本保留。
    """
    granularity = "month" if granularity == "month" else "day"
    utc_start, utc_end = _utc_bounds(start, end)
    period = _period_expr(WalletTransaction.created_at, granularity)
    gross = func.abs(WalletTransaction.amount)
    net = func.coalesce(func.nullif(WithdrawalRequest.net_amount, 0), gross)
    measures = {"withdraw_fee": gross - net, "withdraw_paid": net}
    columns = [
        func.sum(case((WalletTransaction.type.in_(types), measures.get(key, gross)), else_=0)).label(key)
        for key, _label, types in SUMMARY_COLUMNS
    ]
    adjust_in = func.sum(
        case(((WalletTransaction.type == T.ADMIN_ADJUST) & (WalletTransaction.amount > 0), WalletTransaction.amount), else_=0)
    ).label("adjust_in")
    adjust_out = func.sum(
        case(((WalletTransaction.type == T.ADMIN_ADJUST) & (WalletTransaction.amount < 0), func.abs(WalletTransaction.amount)), else_=0)
    ).label("adjust_out")
    result = await db.execute(
        select(period.label("p"), *columns, adjust_in, adjust_out)
        .select_from(WalletTransaction)
        .outerjoin(WithdrawalRequest, WithdrawalRequest.id == WalletTransaction.withdrawal_id)
        .where(
            ~select(Order.id).where(
                Order.id == WalletTransaction.order_id,
                Order.requires_escrow.is_(False),
            ).exists(),
            WalletTransaction.created_at >= utc_start,
            WalletTransaction.created_at < utc_end,
        )
        .group_by("p")
    )
    by_period: dict[str, dict] = {}
    for row in result.mappings().all():
        item = {key: _dec(row[key]) for key, _label, _types in SUMMARY_COLUMNS}
        item["adjust_in"] = _dec(row["adjust_in"])
        item["adjust_out"] = _dec(row["adjust_out"])
        by_period[row["p"]] = item

    income_period = _period_expr(PlatformIncome.created_at, granularity)
    for key, source, amount in (
        await db.execute(
            select(income_period.label("p"), PlatformIncome.source, func.sum(PlatformIncome.amount))
            .where(PlatformIncome.created_at >= utc_start, PlatformIncome.created_at < utc_end)
            .group_by("p", PlatformIncome.source)
        )
    ).all():
        item = by_period.setdefault(key, {k: _ZERO for k, _l, _t in SUMMARY_COLUMNS} | {"adjust_in": _ZERO, "adjust_out": _ZERO})
        item.setdefault("platform_income", _ZERO)
        if source in ("AFTERSALE_SUBSIDY_RECOVERY", "INVITE_REWARD_RECOVERY", "INVITE_REWARD_RECOVERY_REVERSAL"):
            item["coupon_reversal"] += _dec(amount)
        else:
            item["platform_income"] += _dec(amount)

    rows = []
    for key in sorted(by_period):
        item = by_period[key]
        item.setdefault("platform_income", _ZERO)
        # 平台经营净额 = 服务费净收入 - 优惠券净补贴
        item["platform_net"] = item["platform_income"] - (item["coupon_subsidy"] - item["coupon_reversal"])
        rows.append({"period": key, **item})

    totals = {key: sum((row[key] for row in rows), _ZERO) for key in rows[0] if key != "period"} if rows else {}

    # 当前余额快照（不含管理员钱包）
    snapshot_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(Wallet.available_balance), 0),
                func.coalesce(func.sum(Wallet.frozen_balance), 0),
                func.coalesce(func.sum(Wallet.deposit_balance), 0),
            )
            .join(User, User.id == Wallet.user_id)
            .where(User.role != UserRole.ADMIN)
        )
    ).one()
    pending_withdrawals = (
        await db.execute(
            select(func.coalesce(func.sum(WithdrawalRequest.amount), 0)).where(
                WithdrawalRequest.status.in_((WithdrawalStatus.PENDING, WithdrawalStatus.APPROVED))
            )
        )
    ).scalar()
    snapshot = {
        "available_total": _dec(snapshot_row[0]),
        "frozen_total": _dec(snapshot_row[1]),
        "deposit_total": _dec(snapshot_row[2]),
        "pending_withdrawals": _dec(pending_withdrawals),
    }
    return {"granularity": granularity, "rows": rows, "totals": totals, "snapshot": snapshot}


SUMMARY_CSV_HEADERS: list[tuple[str, str]] = (
    [("period", "期间")]
    + [(key, label) for key, label, _types in SUMMARY_COLUMNS]
    + [("adjust_in", "调账加款"), ("adjust_out", "调账扣款"), ("platform_income", "平台服务费净收入"), ("platform_net", "平台经营净额")]
)

BOOSTER_CSV_HEADERS: list[tuple[str, str]] = [
    ("user_id", "打手ID"), ("username", "昵称"), ("booster_level", "等级"), ("settled_orders", "结算单数"),
    ("income", "结算收入"), ("service_fee", "平台服务费"), ("deductions", "赔偿与扣划"), ("net", "净收入"),
    ("withdrawn", "提现打款"),
]


def to_csv(rows: list[dict], headers: list[tuple[str, str]], totals: dict | None = None) -> str:
    """带 BOM 的 UTF-8 CSV，Excel 直接打开不乱码。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([label for _key, label in headers])
    for row in rows:
        cells = [row.get(key, "") for key, _label in headers]
        writer.writerow([
            "'" + value if isinstance(value, str) and (
                value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\n", "\r"))
            ) else value for value in cells
        ])
    if totals:
        writer.writerow(["合计"] + [totals.get(key, "") for key, _label in headers[1:]])
    return "﻿" + buffer.getvalue()
