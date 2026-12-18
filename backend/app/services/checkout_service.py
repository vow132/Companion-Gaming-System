"""Serialize concurrent attempts for the same purchase, in the order transaction."""
import hmac
import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.checkout import CheckoutIntent
from app.models.order import Order
from app.schemas.checkout import CheckoutConfirmation
from app.services.fund_lock_service import lock_fund_users


async def reserve_checkout(db: AsyncSession, buyer_id: int, kind: str, item_id: int, payload):
    confirmation = payload.checkout
    if confirmation is None:
        raise HTTPException(409, detail={"code": "checkout_upgrade_required",
                                         "message": "请刷新页面，核对最新价格后重新下单。"})
    recipient_id = getattr(payload, "designated_booster_id", None)
    if kind == "service":
        from app.models.booster_service import BoosterService

        with db.no_autoflush:
            recipient_id = await db.scalar(select(BoosterService.booster_id).where(BoosterService.id == item_id))
    # Intent INSERT also takes a shared buyer FK lock. Lock participants first,
    # rather than making concurrent intent inserts upgrade shared user locks.
    await lock_fund_users(db, [buyer_id, recipient_id])
    request = [kind, item_id, payload.model_dump(mode="json", exclude={"checkout"})]
    raw = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    fingerprint = hmac.digest(settings.SECRET_KEY.encode(), raw, "sha256").hex()
    key = str(confirmation.intent_id)
    statement = insert(CheckoutIntent).values(buyer_id=buyer_id, intent_id=key, fingerprint=fingerprint)
    # A duplicate waits for the first transaction to commit or roll back.
    await db.execute(statement.on_duplicate_key_update(intent_id=statement.inserted.intent_id))
    intent = (await db.scalars(select(CheckoutIntent).where(
        CheckoutIntent.buyer_id == buyer_id, CheckoutIntent.intent_id == key,
    ).with_for_update())).one()
    if intent.fingerprint != fingerprint:
        raise HTTPException(409, detail={"code": "checkout_changed", "order_id": intent.order_id,
                                         "message": "此前的购买已提交，请先查看原订单。"})
    previous = await db.get(Order, intent.order_id) if intent.order_id else None
    return intent, previous


def verify_quote(confirmation: CheckoutConfirmation | None, unit: Decimal, payable: Decimal) -> None:
    if confirmation and (confirmation.unit_price != unit or confirmation.payable != payable):
        raise HTTPException(409, detail={"code": "quote_changed", "unit_price": str(unit),
                                         "payable": str(payable), "message": "报价已更新，请核对金额后重新确认。"})
