"""Order-scoped eligibility, request deduplication and atomic tip bookkeeping."""

import hashlib
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import aliased, noload

from app.api.notification_utils import notify_user
from app.models.notification import NotificationType
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.order_tip import OrderTip
from app.models.user import User, UserRole
from app.models.wallet import WalletTransaction, WalletTransactionType
from app.schemas.order_tip import CreateOrderTip, OrderTipEligibility, OrderTipItem, OrderTipList, TipRecipient
from app.services.fund_lock_service import lock_fund_users
from app.services.wallet_service import get_wallet_service

ZERO = Decimal("0.00")


def _fail(code: str, message: str, status_code: int = 400):
    raise HTTPException(status_code, detail={"code": code, "message": message})


async def _order(db, order_id: int, *, lock=False):
    query = select(Order).options(noload("*")).where(Order.id == order_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    order = (await db.scalars(query)).one_or_none()
    if order is None:
        _fail("tip_order_not_found", "订单不存在。", 404)
    return order


async def _participants(db, order, viewer):
    if viewer.role == UserRole.ADMIN or viewer.id in (order.user_id, order.booster_id):
        return
    if await db.scalar(
        select(OrderClaim.id).where(OrderClaim.order_id == order.id, OrderClaim.booster_id == viewer.id)
    ):
        return
    _fail("tip_history_forbidden", "只有订单发布人、该单接单达人或管理员可以查看打赏。", 403)


async def _eligible(db, order, viewer):
    if order.user_id != viewer.id:
        return OrderTipEligibility(can_tip=False, reason="仅订单发布人可以打赏。", recipients=[])
    if order.status != OrderStatus.COMPLETED:
        return OrderTipEligibility(can_tip=False, reason="仅已完成订单可以打赏。", recipients=[])
    pending = await db.scalar(
        select(OrderAfterSale.id)
        .where(
            OrderAfterSale.order_id == order.id,
            OrderAfterSale.status == AfterSaleStatus.PENDING,
        )
        .limit(1)
    )
    if pending:
        return OrderTipEligibility(can_tip=False, reason="订单售后处理中，暂时不能打赏。", recipients=[])
    claims = (
        await db.execute(select(OrderClaim.booster_id, OrderClaim.status).where(OrderClaim.order_id == order.id))
    ).all()
    ids = {uid for uid, state in claims if state == ClaimLifecycleStatus.SETTLED}
    # Completed legacy orders can predate per-claim lifecycle records.
    if not claims and order.booster_id:
        ids.add(order.booster_id)
    ids.discard(viewer.id)
    recipients = (
        (
            await db.execute(
                select(User.id, User.username).where(
                    User.id.in_(ids), User.role == UserRole.BOOSTER, User.is_active.is_(True)
                )
            )
        ).all()
        if ids
        else []
    )
    return OrderTipEligibility(
        can_tip=bool(recipients),
        reason=None if recipients else "该单没有已完成服务且可收款的达人。",
        recipients=[TipRecipient(id=uid, name=name) for uid, name in recipients],
    )


async def eligibility(db, order_id, viewer):
    order = await _order(db, order_id)
    await _participants(db, order, viewer)
    return await _eligible(db, order, viewer)


def _query():
    debit, credit = aliased(WalletTransaction), aliased(WalletTransaction)
    return (
        select(OrderTip, debit.id, credit.id)
        .outerjoin(debit, (debit.tip_id == OrderTip.id) & (debit.type == WalletTransactionType.TIP_PAYMENT))
        .outerjoin(
            credit,
            (credit.tip_id == OrderTip.id) & (credit.type == WalletTransactionType.TIP_INCOME),
        )
    )


def _item(row):
    tip, debit_id, credit_id = row
    return OrderTipItem(
        id=tip.id,
        order_id=tip.order_id,
        sender_id=tip.sender_id,
        sender_name=tip.sender_name,
        recipient_id=tip.recipient_id,
        recipient_name=tip.recipient_name,
        amount=tip.amount,
        service_fee=tip.service_fee,
        paid_amount=tip.amount,
        received_amount=tip.amount - tip.service_fee,
        sender_transaction_id=debit_id,
        recipient_transaction_id=credit_id,
        created_at=tip.created_at,
    )


async def get_tip(db, tip_id):
    return _item((await db.execute(_query().where(OrderTip.id == tip_id))).one())


async def create_tip(db, order_id: int, viewer: User, payload: CreateOrderTip):
    # Fast replay stays independent of later order status changes.
    fingerprint = hashlib.sha256(f"{order_id}:{payload.recipient_id}:{payload.amount:.2f}".encode()).hexdigest()
    key = str(payload.idempotency_key)
    with db.no_autoflush:
        previous = (
            await db.scalars(select(OrderTip).where(OrderTip.sender_id == viewer.id, OrderTip.idempotency_key == key))
        ).one_or_none()
    if previous:
        if previous.fingerprint != fingerprint:
            _fail("tip_idempotency_conflict", "该打赏请求已提交，不能使用同一请求修改金额或达人。", 409)
        return await get_tip(db, previous.id)
    with db.no_autoflush:
        order = await _order(db, order_id)
    if order.user_id != viewer.id:
        _fail("tip_owner_required", "仅订单发布人可以打赏。", 403)
    if payload.recipient_id == viewer.id:
        _fail("tip_self_forbidden", "不能给自己打赏。")
    # A recipient must exist before inserting a foreign-key-backed intent.
    with db.no_autoflush:
        recipient = await db.get(User, payload.recipient_id)
    if recipient is None:
        _fail("tip_recipient_ineligible", "请选择该订单已完成服务的达人。")
    # Match accept, checkout and after-sale: sorted users -> bare order -> wallets.
    # The order lock must not eager-join users/game/service and lock them earlier.
    await lock_fund_users(db, [viewer.id, payload.recipient_id])
    order = await _order(db, order_id, lock=True)
    statement = insert(OrderTip).values(
        order_id=order_id,
        sender_id=viewer.id,
        recipient_id=payload.recipient_id,
        sender_name=viewer.username,
        recipient_name=recipient.username,
        amount=payload.amount,
        service_fee=ZERO,
        idempotency_key=key,
        fingerprint=fingerprint,
    )
    await db.execute(statement.on_duplicate_key_update(idempotency_key=statement.inserted.idempotency_key))
    tip = (
        await db.scalars(
            select(OrderTip)
            .where(OrderTip.sender_id == viewer.id, OrderTip.idempotency_key == key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()
    if tip.fingerprint != fingerprint:
        _fail("tip_idempotency_conflict", "该打赏请求已提交，不能使用同一请求修改金额或达人。", 409)
    recorded = await db.scalar(select(func.count(WalletTransaction.id)).where(WalletTransaction.tip_id == tip.id))
    if recorded == 2:
        return await get_tip(db, tip.id)
    if recorded:
        _fail("tip_ledger_incomplete", "该笔打赏账务待核查，请联系平台。", 409)
    gate = await _eligible(db, order, viewer)
    if not gate.can_tip:
        _fail("tip_order_ineligible", gate.reason or "订单当前不能打赏。")
    if payload.recipient_id not in {item.id for item in gate.recipients}:
        _fail("tip_recipient_ineligible", "只能向该订单已完成服务的接单达人打赏。")
    wallets = get_wallet_service(db)
    locked = {}
    for uid in sorted([viewer.id, payload.recipient_id]):
        wallet = await wallets.get_or_create_wallet(uid)
        locked[uid] = await wallets._lock_wallet(wallet.id)
    # booster_id remains NULL: ordinary settlement uses a separate unique order/booster/type key.
    await wallets._apply(
        locked[viewer.id],
        tx_type=WalletTransactionType.TIP_PAYMENT,
        amount=-payload.amount,
        available_delta=-payload.amount,
        order_id=order_id,
        tip_id=tip.id,
        operator_id=viewer.id,
        remark=f"订单打赏 #{tip.id} → 用户 {payload.recipient_id}",
    )
    await wallets._apply(
        locked[payload.recipient_id],
        tx_type=WalletTransactionType.TIP_INCOME,
        amount=payload.amount,
        available_delta=payload.amount,
        income_delta=payload.amount,
        order_id=order_id,
        tip_id=tip.id,
        operator_id=viewer.id,
        remark=f"订单打赏 #{tip.id} ← 用户 {viewer.id}",
    )
    await notify_user(
        db,
        user_id=payload.recipient_id,
        type=NotificationType.SYSTEM_ANNOUNCEMENT,
        title="收到订单打赏",
        content=f"{viewer.username} 在订单 #{order_id} 打赏了 ¥{payload.amount:.2f}，已转入你的可用余额。",
        link=f"/orders/{order_id}",
        ref_id=tip.id,
    )
    return await get_tip(db, tip.id)


async def list_tips(db, *, page=1, page_size=20, order_id=None, sender_id=None, recipient_id=None):
    conditions = []
    for field, value in (
        (OrderTip.order_id, order_id),
        (OrderTip.sender_id, sender_id),
        (OrderTip.recipient_id, recipient_id),
    ):
        if value is not None:
            conditions.append(field == value)
    total = await db.scalar(select(func.count(OrderTip.id)).where(*conditions))
    rows = (
        await db.execute(
            _query()
            .where(*conditions)
            .order_by(OrderTip.created_at.desc(), OrderTip.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return OrderTipList(items=[_item(row) for row in rows], total=total or 0, page=page, page_size=page_size)


async def order_history(db, order_id, viewer, *, page=1, page_size=20):
    order = await _order(db, order_id)
    await _participants(db, order, viewer)
    # Other claimants only see tips addressed to themselves.
    recipient_id = None if viewer.role == UserRole.ADMIN or viewer.id == order.user_id else viewer.id
    return await list_tips(db, order_id=order_id, recipient_id=recipient_id, page=page, page_size=page_size)
