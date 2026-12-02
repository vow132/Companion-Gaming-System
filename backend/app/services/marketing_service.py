"""营销：优惠券、新人首单立减、邀请返利（2026-11-29）。

资金口径（平台出钱补贴，老板只付差价）
--------------------------------------
- 下单托管：老板可用余额只冻结 ``托管总额 - 优惠``（ESCROW_HOLD），优惠部分由
  平台补进同一单的托管（COUPON_SUBSIDY：只加冻结、不动可用）。这样结算、
  服务费、打手入账都和原价订单完全一样，打手拿到的钱不受优惠影响。
- 退款 / 取消：托管退回时先按比例收回补贴（COUPON_SUBSIDY_REVERSAL：只减
  冻结），剩下的才退回老板可用余额。补贴因此永远不会变成老板可提现的钱。
  比例 = 补贴总额 / 托管总额，部分结算、部分退款时各按比例分摊。
- 订单一单都没打款就整单取消时，券退还给用户（未过期仍可再用）。

券的规则
--------
- 满减：托管总额（不含优惠）≥ 门槛才能用；优惠不超过托管总额。
- 适用范围：全部 / 平台商品 / 自定义发单。达人服务卡暂不支持用券。
- 仅限首单：该用户此前没有任何未取消的订单（作为下单 / 发单人）。
- 管理员发单不走托管，不能用券。
- 发放：领券中心自助领取、注册自动发（新人券）、邀请返利、后台手动发放；
  每张模板有总量上限和每人限领张数。
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.marketing import (
    AUTO_INVITE_INVITEE,
    AUTO_INVITE_INVITER,
    AUTO_NEW_USER,
    SCOPE_ALL,
    SCOPE_CUSTOM,
    SCOPE_PRODUCT,
    STATUS_UNUSED,
    STATUS_USED,
    CouponTemplate,
    InviteReward,
    UserCoupon,
)
from app.models.order import Order, OrderStatus
from app.models.user import User
from app.models.wallet import WalletTransaction, WalletTransactionType

_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _dec(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


def coupon_display_status(coupon: UserCoupon, now: datetime | None = None) -> str:
    if coupon.status == STATUS_USED:
        return "USED"
    if coupon.expires_at <= (now or _now()):
        return "EXPIRED"
    return "UNUSED"


# ── 发放 ─────────────────────────────────────────────────────────────────


async def _lock_user(db: AsyncSession, user_id: int) -> None:
    """同一用户的领券 / 用券串行化（防双击超领、一张券并发用两次）。"""
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())


async def issue_from_template(
    db: AsyncSession, user_id: int, template: CouponTemplate, *, source: str, enforce_limits: bool = True
) -> UserCoupon | None:
    """按模板给用户发一张券；超出总量 / 每人上限时返回 None（enforce_limits=False 时只看总量）。"""
    if not template.is_active:
        return None
    await _lock_user(db, user_id)
    if enforce_limits:
        owned = (
            await db.execute(
                select(func.count(UserCoupon.id)).where(
                    UserCoupon.user_id == user_id, UserCoupon.template_id == template.id
                )
            )
        ).scalar() or 0
        if owned >= max(int(template.per_user_limit or 1), 1):
            return None
    taken = await db.execute(
        update(CouponTemplate)
        .where(
            CouponTemplate.id == template.id,
            (CouponTemplate.total_quantity.is_(None)) | (CouponTemplate.issued_count < CouponTemplate.total_quantity),
        )
        .values(issued_count=CouponTemplate.issued_count + 1)
    )
    if taken.rowcount != 1:
        return None
    coupon = UserCoupon(
        user_id=user_id,
        template_id=template.id,
        name=template.name,
        discount_amount=template.discount_amount,
        min_order_amount=template.min_order_amount,
        scope=template.scope,
        first_order_only=template.first_order_only,
        status=STATUS_UNUSED,
        source=source,
        expires_at=_now() + timedelta(days=max(int(template.valid_days or 1), 1)),
    )
    db.add(coupon)
    await db.flush()
    return coupon


async def _active_templates(db: AsyncSession, auto_issue: str) -> list[CouponTemplate]:
    return list(
        (
            await db.execute(
                select(CouponTemplate).where(
                    CouponTemplate.auto_issue == auto_issue, CouponTemplate.is_active.is_(True)
                )
            )
        ).scalars().all()
    )


async def claim(db: AsyncSession, user: User, template_id: int) -> UserCoupon:
    template = await db.get(CouponTemplate, template_id)
    if template is None or not template.is_active or not template.claimable:
        raise _bad("这张券已下架")
    coupon = await issue_from_template(db, user.id, template, source="CLAIM")
    if coupon is None:
        raise _bad("已领完或已达领取上限")
    return coupon


async def ensure_invite_code(db: AsyncSession, user: User) -> str:
    if user.invite_code:
        return user.invite_code
    for _ in range(10):
        code = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(8))
        try:
            async with db.begin_nested():
                await db.execute(update(User).where(User.id == user.id).values(invite_code=code))
            user.invite_code = code
            return code
        except IntegrityError:
            continue
    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="生成邀请码失败，请重试")


async def on_user_registered(db: AsyncSession, user: User, invite_code: str | None) -> None:
    """注册后：绑定邀请人，发新人券（以及被邀请人专属券）。"""
    inviter = None
    code = (invite_code or "").strip().upper()
    if code:
        inviter = (await db.execute(select(User).where(User.invite_code == code))).scalar_one_or_none()
        if inviter is not None and inviter.id != user.id:
            user.invited_by_id = inviter.id
            await db.flush()
        else:
            inviter = None
    for template in await _active_templates(db, AUTO_NEW_USER):
        await issue_from_template(db, user.id, template, source="NEW_USER")
    if inviter is not None:
        for template in await _active_templates(db, AUTO_INVITE_INVITEE):
            await issue_from_template(db, user.id, template, source="INVITE")


async def on_order_completed(db: AsyncSession, order: Order) -> None:
    """被邀请人第一张完成的订单 → 给邀请人发返利券（每个被邀请人只返一次）。"""
    if _dec(order.price) * max(order.max_claims or 1, 1) <= _dec(order.coupon_discount):
        return
    publisher = await db.get(User, order.user_id)
    if publisher is None or publisher.invited_by_id is None:
        return
    paid_by_publisher = await db.scalar(select(func.sum(-WalletTransaction.amount)).where(
        WalletTransaction.order_id == order.id,
        WalletTransaction.type.in_((WalletTransactionType.ESCROW_HOLD, WalletTransactionType.ESCROW_RELEASE)),
    ))
    if _dec(paid_by_publisher) <= _ZERO:
        return
    exists = (
        await db.execute(select(InviteReward.id).where(InviteReward.invitee_id == publisher.id))
    ).scalar_one_or_none()
    if exists is not None:
        return
    templates = await _active_templates(db, AUTO_INVITE_INVITER)
    try:
        async with db.begin_nested():
            reward = InviteReward(inviter_id=publisher.invited_by_id, invitee_id=publisher.id, order_id=order.id)
            db.add(reward)
            await db.flush()
    except IntegrityError:
        return  # 并发完成的另一单已经返过
    issued = 0
    for template in templates:
        # 返利不受「每人限领」约束：邀请多少人就返多少次
        if await issue_from_template(db, publisher.invited_by_id, template, source="INVITE", enforce_limits=False):
            issued += 1
    reward.coupons_issued = issued
    await db.flush()


# ── 使用 ─────────────────────────────────────────────────────────────────


def scope_for_source(order_source: str | None) -> str:
    return SCOPE_PRODUCT if order_source == "PRODUCT" else SCOPE_CUSTOM


async def _has_prior_orders(db: AsyncSession, user_id: int) -> bool:
    count = (
        await db.execute(
            select(func.count(Order.id)).where(Order.user_id == user_id, Order.status != OrderStatus.CANCELLED)
        )
    ).scalar() or 0
    return count > 0


def _eligibility(coupon: UserCoupon, *, scope: str, total: Decimal, has_prior: bool, now: datetime) -> str | None:
    """不能用时返回原因，能用返回 None。"""
    if coupon.status != STATUS_UNUSED:
        return "已使用"
    if coupon.expires_at <= now:
        return "已过期"
    if coupon.scope not in (SCOPE_ALL, scope):
        return "仅限平台商品" if coupon.scope == SCOPE_PRODUCT else "仅限自定义发单"
    if coupon.first_order_only and has_prior:
        return "仅限首单"
    threshold = _dec(coupon.min_order_amount)
    if total < threshold:
        return f"满 ¥{threshold} 可用"
    return None


async def list_for_checkout(db: AsyncSession, user: User, *, scope: str, total: Decimal) -> list[dict]:
    """下单页：用户未使用的券，带可用状态与原因（可用的排前面、优惠大的优先）。"""
    now = _now()
    coupons = (
        await db.execute(
            select(UserCoupon).where(
                UserCoupon.user_id == user.id, UserCoupon.status == STATUS_UNUSED, UserCoupon.expires_at > now
            )
        )
    ).scalars().all()
    has_prior = await _has_prior_orders(db, user.id)
    total = _dec(total)
    items = []
    for coupon in coupons:
        reason = _eligibility(coupon, scope=scope, total=total, has_prior=has_prior, now=now)
        items.append({
            "coupon": coupon,
            "usable": reason is None,
            "reason": reason,
            "discount": min(_dec(coupon.discount_amount), total) if reason is None else _ZERO,
        })
    items.sort(key=lambda item: (not item["usable"], -item["discount"], item["coupon"].expires_at))
    return items


async def reserve_for_order(
    db: AsyncSession, user: User, coupon_id: int, *, scope: str, total: Decimal
) -> tuple[UserCoupon, Decimal]:
    """校验并锁定一张券，返回 (券, 实际优惠)；调用方建单后调 ``attach_to_order``。"""
    await _lock_user(db, user.id)
    coupon = (
        await db.execute(select(UserCoupon).where(UserCoupon.id == coupon_id).with_for_update().execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if coupon is None or coupon.user_id != user.id:
        raise _bad("优惠券不存在")
    now = _now()
    reason = _eligibility(
        coupon, scope=scope, total=_dec(total), has_prior=await _has_prior_orders(db, user.id), now=now
    )
    if reason is not None:
        raise _bad(f"这张券不能用：{reason}")
    discount = min(_dec(coupon.discount_amount), _dec(total))
    return coupon, discount


async def attach_to_order(db: AsyncSession, coupon: UserCoupon, order: Order, discount: Decimal) -> None:
    """建单后：平台补贴进托管、券标记已用。"""
    from app.services.wallet_service import get_wallet_service

    order.coupon_id = coupon.id
    order.coupon_discount = discount
    coupon.status = STATUS_USED
    coupon.order_id = order.id
    coupon.used_at = _now()
    if discount > _ZERO:
        wallet_service = get_wallet_service(db)
        wallet = await wallet_service.get_or_create_wallet(order.user_id)
        await wallet_service._apply(
            wallet,
            tx_type=WalletTransactionType.COUPON_SUBSIDY,
            amount=discount,
            available_delta=_ZERO,
            frozen_delta=discount,
            order_id=order.id,
            remark=f"订单 #{order.id} 优惠券「{coupon.name}」平台补贴",
        )
    await db.flush()


async def _subsidy_ledger(db: AsyncSession, order_id: int) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """补贴总额、已收回补贴、原始托管及已释放总额（含补贴）。"""
    rows = (
        await db.execute(
            select(WalletTransaction.type, func.coalesce(func.sum(WalletTransaction.amount), 0))
            .where(
                WalletTransaction.order_id == order_id,
                WalletTransaction.type.in_((
                    WalletTransactionType.COUPON_SUBSIDY,
                    WalletTransactionType.COUPON_SUBSIDY_REVERSAL,
                    WalletTransactionType.ESCROW_HOLD,
                    WalletTransactionType.ESCROW_RELEASE,
                )),
            )
            .group_by(WalletTransaction.type)
        )
    ).all()
    totals = {tx_type: _dec(amount) for tx_type, amount in rows}
    subsidy = totals.get(WalletTransactionType.COUPON_SUBSIDY, _ZERO)
    reclaimed = -totals.get(WalletTransactionType.COUPON_SUBSIDY_REVERSAL, _ZERO)
    gross = -totals.get(WalletTransactionType.ESCROW_HOLD, _ZERO) + subsidy
    released = totals.get(WalletTransactionType.ESCROW_RELEASE, _ZERO) + reclaimed
    return subsidy, reclaimed, gross, released


async def subsidy_reclaim_share(db: AsyncSession, order: Order, *, release: Decimal) -> Decimal:
    """Calculate the coupon-funded part of an escrow release without changing the ledger."""
    if not order.coupon_id or _dec(order.coupon_discount) <= _ZERO:
        return _ZERO
    subsidy, reclaimed, gross, released = await _subsidy_ledger(db, order.id)
    remaining = subsidy - reclaimed
    if remaining <= _ZERO or gross <= _ZERO:
        return _ZERO
    cumulative = ((released + release) * subsidy / gross).quantize(_CENT, rounding=ROUND_HALF_UP)
    return min(max(cumulative - reclaimed, _ZERO), remaining, release)


async def reclaim_subsidy(db: AsyncSession, order: Order, *, release: Decimal) -> Decimal:
    share = await subsidy_reclaim_share(db, order, release=release)
    if share <= _ZERO:
        return _ZERO
    from app.services.wallet_service import get_wallet_service

    wallet_service = get_wallet_service(db)
    wallet = await wallet_service.get_or_create_wallet(order.user_id)
    await wallet_service._apply(
        wallet,
        tx_type=WalletTransactionType.COUPON_SUBSIDY_REVERSAL,
        amount=-share,
        available_delta=_ZERO,
        frozen_delta=-share,
        order_id=order.id,
        remark=f"订单 #{order.id} 退款，收回优惠券补贴",
    )
    return share


async def restore_coupon_if_unserved(db: AsyncSession, order: Order, *, held_after: Decimal) -> bool:
    """仅未服务且托管和补贴全部退回时退券；零元到账也可能已经消耗补贴。"""
    from app.models.order import ClaimLifecycleStatus, OrderClaim

    if not order.coupon_id or held_after > _ZERO:
        return False
    if order.completed_at is not None or order.status == OrderStatus.COMPLETED:
        return False
    paid = (
        await db.execute(
            select(func.count(WalletTransaction.id)).where(
                WalletTransaction.order_id == order.id,
                WalletTransaction.type.in_((
                    WalletTransactionType.ORDER_PAYMENT,
                    WalletTransactionType.SERVICE_FEE_SETTLE,
                )),
            )
        )
    ).scalar() or 0
    if paid:
        return False
    settled = await db.scalar(select(OrderClaim.id).where(
        OrderClaim.order_id == order.id,
        or_(OrderClaim.status == ClaimLifecycleStatus.SETTLED, OrderClaim.settled_at.is_not(None)),
    ).limit(1))
    if settled is not None:
        return False
    subsidy, reclaimed, _, _ = await _subsidy_ledger(db, order.id)
    if subsidy > reclaimed:
        return False
    # Compare-and-set preserves idempotency and cannot reset a coupon already
    # reused on another order. Legacy orders without subsidy rows remain valid.
    result = await db.execute(update(UserCoupon).where(
        UserCoupon.id == order.coupon_id,
        UserCoupon.status == STATUS_USED,
        UserCoupon.order_id == order.id,
    ).values(status=STATUS_UNUSED, order_id=None, used_at=None))
    await db.flush()
    return bool(result.rowcount)


# ── 统计 ─────────────────────────────────────────────────────────────────


async def template_stats(db: AsyncSession) -> dict[int, dict]:
    rows = (
        await db.execute(
            select(UserCoupon.template_id, UserCoupon.status, func.count(UserCoupon.id))
            .where(UserCoupon.template_id.is_not(None))
            .group_by(UserCoupon.template_id, UserCoupon.status)
        )
    ).all()
    stats: dict[int, dict] = {}
    for template_id, coupon_status, count in rows:
        item = stats.setdefault(template_id, {"issued": 0, "used": 0})
        item["issued"] += int(count)
        if coupon_status == STATUS_USED:
            item["used"] += int(count)
    return stats


async def invite_summary(db: AsyncSession, user: User) -> dict:
    invited = (await db.execute(select(func.count(User.id)).where(User.invited_by_id == user.id))).scalar() or 0
    rewarded = (
        await db.execute(select(func.count(InviteReward.id)).where(InviteReward.inviter_id == user.id))
    ).scalar() or 0
    return {"invited": int(invited), "rewarded": int(rewarded)}
