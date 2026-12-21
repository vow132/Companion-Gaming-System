"""Monthly cash spending ledger; excludes the subsequent escrow settlement."""

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType

_TZ = ZoneInfo("Asia/Shanghai")
_SPENDING_TYPES = (
    WalletTransactionType.ESCROW_HOLD, WalletTransactionType.ESCROW_RELEASE,
    WalletTransactionType.AFTERSALE_REFUND, WalletTransactionType.TIP_PAYMENT,
)
_LABELS = {
    WalletTransactionType.ESCROW_HOLD: "订单托管支出",
    WalletTransactionType.ESCROW_RELEASE: "订单取消退款",
    WalletTransactionType.AFTERSALE_REFUND: "售后退款",
    WalletTransactionType.TIP_PAYMENT: "订单打赏支出",
}


def month_bounds(month: str) -> tuple[datetime, datetime]:
    from datetime import UTC
    year, number = map(int, month.split("-"))
    start = datetime(year, number, 1, tzinfo=_TZ)
    end = datetime(year + (number == 12), 1 if number == 12 else number + 1, 1, tzinfo=_TZ)
    return start.astimezone(UTC).replace(tzinfo=None), end.astimezone(UTC).replace(tzinfo=None)


def _cell(value) -> str:
    text = str(value or "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text


async def iter_spending_csv(user_id: int, month: str):
    from datetime import UTC
    from app.db.session import async_session_factory
    start, end = month_bounds(month)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("时间（北京时间）", "订单号", "类型", "支出金额（退款为负）", "备注"))
    yield ("\ufeff" + output.getvalue()).encode("utf-8")
    # Streaming happens after the request dependency may have been closed.
    # Each bounded batch owns and closes its session, including client aborts.
    filters = (Wallet.user_id == user_id, WalletTransaction.created_at >= start,
               WalletTransaction.created_at < end, WalletTransaction.type.in_(_SPENDING_TYPES))
    async with async_session_factory() as db:
        upper_id = await db.scalar(select(func.max(WalletTransaction.id)).join(Wallet).where(*filters)) or 0
    last_id = 0
    while last_id < upper_id:
        async with async_session_factory() as db:
            rows = (await db.execute(select(WalletTransaction).join(Wallet).where(
                *filters, WalletTransaction.id > last_id, WalletTransaction.id <= upper_id,
            ).order_by(WalletTransaction.id).limit(500))).scalars().all()
        if not rows:
            break
        output.seek(0)
        output.truncate(0)
        for row in rows:
            time = row.created_at.replace(tzinfo=UTC).astimezone(_TZ)
            writer.writerow((time.strftime("%Y-%m-%d %H:%M:%S"), row.order_id or "",
                             _LABELS[row.type], f"{-row.amount:.2f}", _cell(row.remark)))
        yield output.getvalue().encode("utf-8")
        last_id = rows[-1].id
