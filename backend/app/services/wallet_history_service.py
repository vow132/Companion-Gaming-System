"""Wallet category filters and signed keyset pagination."""

import base64
import hashlib
import hmac
import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from app.core.config import settings
from app.models.wallet import WalletTransaction, WalletTransactionType as T

TRANSACTION_CATEGORIES = {
    "spend": (T.ESCROW_HOLD, T.ORDER_PAYMENT, T.SERVICE_FEE_SETTLE, T.TIP_PAYMENT, T.COUPON_SUBSIDY, T.COUPON_SUBSIDY_REVERSAL),
    "recharge": (T.RECHARGE, T.RECHARGE_REVERSAL),
    "refund": (T.ESCROW_RELEASE, T.AFTERSALE_REFUND, T.CANCEL_COMPENSATION_IN, T.ADMIN_ADJUST),
    "income": (T.ORDER_INCOME, T.TIP_INCOME),
    "withdraw": (T.WITHDRAWAL_FREEZE, T.WITHDRAWAL_REFUND, T.WITHDRAWAL_PAID),
}


def wallet_cursor(last, *, user_id: int, category: str | None, page_size: int, page: int, total: int) -> str:
    data = {"v": 1, "user": user_id, "category": category or "all", "size": page_size, "page": page,
            "id": last.id, "time": last.created_at.isoformat(), "total": total}
    encoded = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(settings.SECRET_KEY.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + "." + signature


def decode_wallet_cursor(token: str, *, user_id: int, category: str | None, page_size: int, page: int) -> dict:
    try:
        encoded, signature = token.split(".")
        expected = hmac.new(settings.SECRET_KEY.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        data = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if (data["v"], data["user"], data["category"], data["size"], data["page"]) != (1, user_id, category or "all", page_size, page):
            raise ValueError("scope")
        data["time"] = datetime.fromisoformat(data["time"])
        if data["time"].tzinfo is not None:
            data["time"] = data["time"].replace(tzinfo=None)
        return data
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, "分页游标已失效，请刷新流水列表") from exc


async def list_wallet_cursor(db, wallet_id: int, *, cursor: str, user_id: int, category: str | None, page_size: int, page: int):
    data = decode_wallet_cursor(cursor, user_id=user_id, category=category, page_size=page_size, page=page)
    conditions = [WalletTransaction.wallet_id == wallet_id, or_(
        WalletTransaction.created_at < data["time"],
        and_(WalletTransaction.created_at == data["time"], WalletTransaction.id < data["id"]),
    )]
    types = TRANSACTION_CATEGORIES.get(category)
    if types:
        conditions.append(WalletTransaction.type.in_(types))
    rows = list((await db.scalars(select(WalletTransaction).where(*conditions)
                                 .order_by(WalletTransaction.created_at.desc(), WalletTransaction.id.desc())
                                 .limit(page_size))).all())
    return rows, data["total"]
