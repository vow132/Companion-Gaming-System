"""Acquire funding participants before any order, wallet or FK parent locks."""

from fastapi import HTTPException
from sqlalchemy import select

from app.models.marketing import InviteReward
from app.models.order import Order, OrderClaim
from app.models.order_after_sale import OrderAfterSale
from app.models.user import User


async def lock_fund_users(db, user_ids, *, skip_locked=False):
    # Individual primary-key reads make the order explicit for every MySQL plan.
    audit = db.info.get("admin_audit")
    user_ids = [*user_ids, getattr(audit, "actor_id", None)]
    with db.no_autoflush:
        for user_id in sorted({int(value) for value in user_ids if value is not None}):
            _snapshots(db)
            if user_id in db.info.setdefault("fund_locked_users", set()):
                continue
            locked = await db.scalar(select(User.id).where(User.id == user_id).with_for_update(skip_locked=skip_locked))
            if skip_locked and locked is None:
                return False
            if locked is not None:
                _snapshots(db)
                db.info.setdefault("fund_locked_users", set()).add(user_id)
    return True


def _snapshots(db):
    transaction = db.sync_session.get_transaction()
    if db.info.get("fund_snapshot_transaction") is not transaction:
        db.info["fund_snapshot_transaction"] = transaction
        db.info["fund_order_snapshots"] = {}
        db.info["fund_locked_users"] = set()
        db.info["claim_media_scopes"] = {}
    return db.info.setdefault("fund_order_snapshots", {})


def _changed():
    raise HTTPException(409, detail={"code": "fund_participants_changed", "message": "订单接单信息已更新，请刷新后重试。"})


async def _participants(db, order_ids):
    rows = (await db.execute(select(Order.id, Order.user_id, Order.booster_id, Order.designated_booster_id)
                             .where(Order.id.in_(order_ids)))).all()
    result = {row[0]: {value for value in row[1:] if value is not None} for row in rows}
    for oid, booster_id in (await db.execute(select(OrderClaim.order_id, OrderClaim.booster_id)
                                            .where(OrderClaim.order_id.in_(order_ids)))).all():
        result.setdefault(oid, set()).add(booster_id)
    for oid, requester_id, booster_id in (await db.execute(
        select(OrderAfterSale.order_id, OrderAfterSale.requester_id, OrderAfterSale.booster_id)
        .where(OrderAfterSale.order_id.in_(order_ids))
    )).all():
        result.setdefault(oid, set()).update(uid for uid in (requester_id, booster_id) if uid is not None)
    # Completion can issue the publisher's first-order reward; refunds can
    # recover an existing reward from its original inviter's wallet.
    for oid, inviter_id in (await db.execute(
        select(Order.id, User.invited_by_id).join(User, User.id == Order.user_id)
        .where(Order.id.in_(order_ids), User.invited_by_id.is_not(None))
    )).all():
        result.setdefault(oid, set()).add(inviter_id)
    for oid, inviter_id in (await db.execute(
        select(InviteReward.order_id, InviteReward.inviter_id).where(InviteReward.order_id.in_(order_ids))
    )).all():
        result.setdefault(oid, set()).add(inviter_id)
    return result


async def lock_fund_orders_users(db, order_ids):
    """A scheduler page must acquire users across all candidate orders at once."""
    with db.no_autoflush:
        members = await _participants(db, order_ids)
        all_ids = {uid for group in members.values() for uid in group}
        await lock_fund_users(db, all_ids)
        snapshots = _snapshots(db)
        for oid in members:
            snapshots.setdefault(oid, frozenset(all_ids))


async def lock_fund_order_users(db, order_id, extra_user_ids=(), *, skip_locked=False):
    with db.no_autoflush:
        members = (await _participants(db, [order_id])).get(order_id, set())
        planned = members | {uid for uid in extra_user_ids if uid is not None}
        snapshots = _snapshots(db)
        if order_id in snapshots and not members.issubset(snapshots[order_id]):
            _changed()
        if not await lock_fund_users(db, planned, skip_locked=skip_locked):
            return None
        snapshots.setdefault(order_id, frozenset(planned))
        return snapshots[order_id]


async def lock_fund_order(db, order_id, extra_user_ids=(), *, skip_locked=False):
    """Keep ORM relationships readable without joining them into an order lock."""
    with db.no_autoflush:
        known = await lock_fund_order_users(db, order_id, extra_user_ids, skip_locked=skip_locked)
        if known is None:
            return None
        row = await db.scalar(select(Order.id).where(Order.id == order_id).with_for_update(skip_locked=skip_locked))
        if row is None:
            return None
        if not (await _participants(db, [order_id])).get(order_id, set()).issubset(known):
            _changed()
        return await db.scalar(select(Order).where(Order.id == order_id).execution_options(populate_existing=True))


async def lock_claim_media_users(db, order_id, actor_id):
    # Media changes one issuer's claim, not other claimants' wallets. Lock only
    # that issuer and the immutable publisher, before Target/Order locks.
    with db.no_autoflush:
        publisher = await db.scalar(select(Order.user_id).where(Order.id == order_id))
        _snapshots(db)
        scopes = db.info.setdefault("claim_media_scopes", {})
        wanted = {uid for uid in (publisher, actor_id) if uid is not None}
        if (order_id, actor_id) in scopes and not wanted.issubset(scopes[(order_id, actor_id)]):
            _changed()
        await lock_fund_users(db, [publisher, actor_id])
        scopes.setdefault((order_id, actor_id), frozenset(wanted))


async def lock_claim_media_order(db, order_id, actor_id):
    await lock_claim_media_users(db, order_id, actor_id)
    await db.execute(select(Order.id).where(Order.id == order_id).with_for_update())
    return await db.scalar(select(Order).where(Order.id == order_id).execution_options(populate_existing=True))
