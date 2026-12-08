"""Export uncertain historical settlement/rebate findings without changing funds.

Run after upgrading the schema, preferably with a SELECT-only database account::

    AUDIT_DATABASE_URL='mysql+aiomysql://reader:...@host/database' \
      python -m scripts.audit_historical_finance --output historical-finance.csv

Only numeric identifiers, observed amounts, timestamps and fixed classifications
are exported. Names, free-form order text, contacts, accounts and credentials are
never selected. Findings cannot determine the original administrator's award or
the applicable historical commission tier; they are not instructions to adjust
balances. No --apply option exists. --include-consistent also exports fees that
match the order snapshot, since an explicit net award can look identical to a
normal fee settlement. The database scan uses a consistent READ ONLY transaction.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.marketing import InviteReward
from app.models.order import Order
from app.models.wallet import WalletTransaction, WalletTransactionType

_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")
FIELDS = (
    "issue", "certainty", "fee_transaction_id", "reward_id", "order_id", "publisher_id",
    "booster_id", "inviter_id", "invitee_id", "order_status", "observed_at_utc", "price",
    "snapshot_fee_rate", "snapshot_fee", "observed_payout", "observed_payment", "observed_fee",
    "fee_difference", "observed_escrow", "coupons_issued", "linked_coupon_count", "review_note",
)
_FEE_NOTE = "无法确定原净额裁定或当时分成档位；核对原审批记录，禁止据此自动退款或调账"
_INVITE_NOTE = "无法确定旧返利券与奖励的对应关系；禁止按用户名、时间或金额猜测关联及调账"


def _money(value) -> Decimal | None:
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP) if value is not None else None


def _finding(issue: str, **values) -> dict:
    return {**dict.fromkeys(FIELDS, ""), "issue": issue, "certainty": "UNDETERMINED", **values}


def fee_finding(row: dict, ledger: dict, *, include_consistent: bool = False) -> dict | None:
    """Classify observed evidence without inferring an intended refund amount."""
    price = _money(row["price"])
    rate = _money(row["snapshot_fee_rate"])
    fee = -(_money(row["fee_signed"]) or _ZERO)
    payout = _money(ledger.get(WalletTransactionType.ORDER_INCOME))
    payment = _money(ledger.get(WalletTransactionType.ORDER_PAYMENT))
    payment = -payment if payment is not None else None
    snapshot_fee = (price * rate / 100).quantize(_CENT, rounding=ROUND_HALF_UP) if (
        price is not None and price > 0 and rate is not None and 0 <= rate <= 100
    ) else None
    if row["booster_id"] is None:
        issue = "MISSING_BOOSTER_KEY"
    elif payout is None:
        issue = "MISSING_ORDER_INCOME"
    elif price is None or price <= 0 or fee < 0 or payout < 0 or payout + fee != price or (
        payment is not None and payment != payout
    ):
        issue = "INCONSISTENT_SETTLEMENT_LEDGER"
    elif snapshot_fee is None:
        issue = "MISSING_OR_INVALID_FEE_SNAPSHOT"
    elif fee != snapshot_fee:
        issue = "POSSIBLE_PARTIAL_AWARD_FEE"
    elif include_consistent:
        issue = "AWARD_TYPE_UNDETERMINED"
    else:
        return None
    return _finding(
        issue, fee_transaction_id=row["fee_transaction_id"], order_id=row["order_id"],
        publisher_id=row["publisher_id"], booster_id=row["booster_id"], order_status=row["order_status"],
        observed_at_utc=row["observed_at_utc"], price=price, snapshot_fee_rate=rate,
        snapshot_fee=snapshot_fee, observed_payout=payout, observed_payment=payment, observed_fee=fee,
        fee_difference=fee - snapshot_fee if snapshot_fee is not None else None, review_note=_FEE_NOTE,
    )


async def finance_findings(
    db: AsyncSession, *, page_size: int = 200, before: datetime | None = None,
    order_id: int | None = None, include_consistent: bool = False,
) -> AsyncIterator[dict]:
    """Use keyset pages and explicit safe columns; memory stays bounded."""
    if not 1 <= page_size <= 1000:
        raise ValueError("page_size must be between 1 and 1000")
    cursor = 0
    while True:
        filters = [WalletTransaction.id > cursor, WalletTransaction.type == WalletTransactionType.SERVICE_FEE_SETTLE]
        if before is not None:
            filters.append(WalletTransaction.created_at < before)
        if order_id is not None:
            filters.append(Order.id == order_id)
        rows = (await db.execute(select(
            WalletTransaction.id.label("fee_transaction_id"), Order.id.label("order_id"),
            Order.user_id.label("publisher_id"), WalletTransaction.booster_id,
            WalletTransaction.created_at.label("observed_at_utc"), WalletTransaction.amount.label("fee_signed"),
            Order.price, Order.service_fee_rate.label("snapshot_fee_rate"), Order.status.label("order_status"),
        ).join(Order, Order.id == WalletTransaction.order_id).where(*filters)
          .order_by(WalletTransaction.id).limit(page_size))).mappings().all()
        if not rows:
            break
        order_ids = sorted({row["order_id"] for row in rows})
        amounts = (await db.execute(select(
            WalletTransaction.order_id, WalletTransaction.booster_id, WalletTransaction.type,
            func.sum(WalletTransaction.amount),
        ).where(
            WalletTransaction.order_id.in_(order_ids),
            WalletTransaction.type.in_((WalletTransactionType.ORDER_INCOME, WalletTransactionType.ORDER_PAYMENT)),
        ).group_by(WalletTransaction.order_id, WalletTransaction.booster_id, WalletTransaction.type))).all()
        ledgers = {}
        for oid, bid, kind, amount in amounts:
            ledgers.setdefault((oid, bid), {})[kind] = amount
        for row in rows:
            result = fee_finding(dict(row), ledgers.get((row["order_id"], row["booster_id"]), {}),
                                 include_consistent=include_consistent)
            if result is not None:
                yield result
        cursor = rows[-1]["fee_transaction_id"]

    # The old repair entry point also encountered completed orders with an
    # unallocated escrow remainder. Report the observed hold, never assume the
    # remainder is a fee or an intended refund.
    cursor = 0
    escrow_types = (WalletTransactionType.ESCROW_HOLD, WalletTransactionType.ESCROW_RELEASE,
                    WalletTransactionType.ORDER_PAYMENT, WalletTransactionType.SERVICE_FEE_SETTLE,
                    WalletTransactionType.COUPON_SUBSIDY, WalletTransactionType.COUPON_SUBSIDY_REVERSAL)
    while True:
        filters = [Order.id > cursor, Order.status == "COMPLETED"]
        if before is not None:
            filters.append(Order.created_at < before)
        if order_id is not None:
            filters.append(Order.id == order_id)
        rows = (await db.execute(select(Order.id, Order.user_id, Order.price, Order.status, Order.created_at)
                                  .where(*filters).order_by(Order.id).limit(page_size))).mappings().all()
        if not rows:
            break
        amounts = (await db.execute(select(WalletTransaction.order_id, WalletTransaction.type,
                                            func.sum(WalletTransaction.amount)).where(
            WalletTransaction.order_id.in_([row["id"] for row in rows]), WalletTransaction.type.in_(escrow_types),
        ).group_by(WalletTransaction.order_id, WalletTransaction.type))).all()
        held = {}
        for oid, kind, amount in amounts:
            signed = -amount if kind in (WalletTransactionType.ESCROW_HOLD, WalletTransactionType.ESCROW_RELEASE) else amount
            held[oid] = held.get(oid, _ZERO) + signed
        for row in rows:
            if held.get(row["id"], _ZERO) > 0:
                yield _finding("UNALLOCATED_ESCROW_UNDETERMINED", order_id=row["id"], publisher_id=row["user_id"],
                               price=row["price"], order_status=row["status"], observed_at_utc=row["created_at"],
                               observed_escrow=_money(held[row["id"]]),
                               review_note="无法区分未分配托管是服务费还是应退本金；必须核对原裁定，禁止自动结转或调账")
        cursor = rows[-1]["id"]

    cursor = 0
    while True:
        filters = [InviteReward.id > cursor, InviteReward.coupons_issued > 0]
        if before is not None:
            filters.append(InviteReward.created_at < before)
        if order_id is not None:
            filters.append(InviteReward.order_id == order_id)
        rows = (await db.execute(select(
            InviteReward.id, InviteReward.order_id, InviteReward.inviter_id, InviteReward.invitee_id,
            InviteReward.coupons_issued, InviteReward.coupon_ids, InviteReward.created_at,
        ).where(*filters).order_by(InviteReward.id).limit(page_size))).mappings().all()
        if not rows:
            break
        for row in rows:
            ids = row["coupon_ids"]
            valid = isinstance(ids, list) and all(type(value) is int and value > 0 for value in ids)
            count = len(ids) if valid else 0
            if not valid or count != row["coupons_issued"] or len(set(ids)) != count:
                yield _finding(
                    "MISSING_INVITE_COUPON_LINK" if not count else "INCOMPLETE_INVITE_COUPON_LINK",
                    reward_id=row["id"], order_id=row["order_id"], inviter_id=row["inviter_id"],
                    invitee_id=row["invitee_id"], coupons_issued=row["coupons_issued"], linked_coupon_count=count,
                    observed_at_utc=row["created_at"], review_note=_INVITE_NOTE,
                )
        cursor = rows[-1]["id"]


def csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()
    else:
        value = getattr(value, "value", value)
    result = str(value)
    # Protect even leading whitespace/control characters that spreadsheet
    # importers may skip before interpreting a formula.
    return "'" + result if result.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")) else result


@contextmanager
def csv_destination(destination: str):
    if destination == "-":
        yield sys.stdout
        return
    target = Path(destination).expanduser().absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("output already exists")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8-sig", newline="", dir=target.parent,
                                         prefix=".finance-audit-", delete=False) as stream:
            temporary = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic, exclusive publication; never replace an existing report.
        os.link(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def start_read_only_snapshot(connection) -> None:
    await connection.execute(text("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"))


async def export(args) -> int:
    from app.core.config import settings

    url = os.environ.get("AUDIT_DATABASE_URL") or settings.DB_READ_URL or settings.DB_URL
    if make_url(url).get_backend_name() != "mysql":
        raise ValueError("a MySQL source is required")
    engine = create_async_engine(url, echo=False, isolation_level="REPEATABLE READ",
                                 connect_args={"connect_timeout": 5, "init_command": "SET time_zone='+00:00'"})
    count = 0
    try:
        async with engine.connect() as connection:
            await start_read_only_snapshot(connection)
            try:
                async with AsyncSession(bind=connection, autoflush=False) as db:
                    with csv_destination(args.output) as stream:
                        writer = csv.DictWriter(stream, fieldnames=FIELDS)
                        writer.writeheader()
                        async for finding in finance_findings(db, page_size=args.page_size, before=args.before,
                                                               order_id=args.order_id, include_consistent=args.include_consistent):
                            writer.writerow({key: csv_cell(finding[key]) for key in FIELDS})
                            count += 1
            finally:
                await connection.rollback()
    finally:
        await engine.dispose()
    return count


def _utc_datetime(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)).replace(tzinfo=None)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="只读历史资金对账；不能据此猜测调账，且不导出敏感文本")
    result.add_argument("--output", required=True, help="新CSV文件路径；-表示标准输出，不覆盖已有文件")
    result.add_argument("--before", type=_utc_datetime, help="只检查该UTC时间之前的记录，例如2026-12-06T00:00:00Z")
    result.add_argument("--order-id", type=int, help="仅检查指定订单")
    result.add_argument("--page-size", type=int, default=200, help="每页1–1000行，默认200")
    result.add_argument("--include-consistent", action="store_true", help="包含费率一致但无法证明净额裁定类型的历史服务费")
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        count = asyncio.run(export(args))
    except Exception as exc:
        # Connection exceptions can contain DSNs or values: print only the class.
        print(f"历史对账未完成（{type(exc).__name__}）；未修改账本。", file=sys.stderr)
        return 1
    print(f"只读对账完成：{count}条需人工核对的记录；未修改账本。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
