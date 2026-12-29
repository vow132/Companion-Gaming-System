"""营销接口：我的券 / 领券中心 / 下单选券 / 邀请（用户），模板管理与发放（后台）。"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DatabaseSession, get_current_admin
from app.models.marketing import (
    AUTO_INVITE_INVITEE,
    AUTO_INVITE_INVITER,
    STATUS_UNUSED,
    STATUS_USED,
    CouponTemplate,
    InviteReward,
    UserCoupon,
)
from app.models.user import User
from app.models.wallet import WalletTransaction, WalletTransactionType
from app.schemas.marketing import (
    CheckoutCoupon,
    CouponCenterItem,
    CouponTemplatePayload,
    CouponTemplateResponse,
    GrantRequest,
    InviteInfoResponse,
    MarketingOverview,
    MarketingSettingPayload,
    InviteRewardResponse,
    UserCouponResponse,
)
from app.services import marketing_service

router = APIRouter(prefix="/marketing", tags=["营销"])
admin_router = APIRouter(prefix="/admin/marketing", tags=["admin-marketing"])
AdminUser = Annotated[User, Depends(get_current_admin)]


class InviteRecoveryRequest(BaseModel):
    amount: Decimal = Field(gt=0, allow_inf_nan=False, max_digits=12, decimal_places=2)


@router.get("/invite/recovery")
async def my_invite_recovery(current_user: CurrentUser, db: DatabaseSession):
    return {"recovery_due": await marketing_service.invite_reward_reserve(db, current_user.id)}


@router.post("/invite/recovery")
async def repay_invite_recovery(payload: InviteRecoveryRequest, current_user: CurrentUser, db: DatabaseSession):
    from app.api.rate_limit import enforce_user_limit
    await enforce_user_limit(current_user.id, "invite_recovery", 10, 60, code="marketing_rate_limited")
    amount = await marketing_service.repay_invite_debt(db, current_user, payload.amount)
    return {"recovered": amount, "recovery_due": await marketing_service.invite_reward_reserve(db, current_user.id)}


def _coupon_response(coupon: UserCoupon) -> UserCouponResponse:
    data = UserCouponResponse.model_validate(coupon)
    return data.model_copy(update={"status": marketing_service.coupon_display_status(coupon)})


def _yuan(value) -> str:
    """10 → "10"，9.9 → "9.90"（Decimal.normalize 会把 10 写成 1E+1）。"""
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"))
    return str(amount.quantize(Decimal("1"))) if amount == amount.to_integral_value() else str(amount)


def _reward_label(template: CouponTemplate) -> str:
    threshold = Decimal(str(template.min_order_amount or 0))
    discount = _yuan(template.discount_amount)
    rule = f"满 ¥{_yuan(threshold)} 减 ¥{discount}" if threshold > 0 else f"立减 ¥{discount}"
    return f"{template.name}（{rule}）"


@router.get("/coupons", response_model=list[UserCouponResponse], summary="我的优惠券")
async def my_coupons(
    current_user: CurrentUser,
    db: DatabaseSession,
    status_filter: Literal["UNUSED", "USED", "EXPIRED", "ALL"] = Query(default="ALL", alias="status"),
) -> list[UserCouponResponse]:
    query = select(UserCoupon).where(UserCoupon.user_id == current_user.id)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if status_filter == "USED":
        query = query.where(UserCoupon.status == STATUS_USED)
    elif status_filter in ("UNUSED", "EXPIRED"):
        date_filter = UserCoupon.expires_at > now if status_filter == "UNUSED" else UserCoupon.expires_at <= now
        query = query.where(UserCoupon.status == STATUS_UNUSED, date_filter)
    coupons = (await db.scalars(query.order_by(UserCoupon.created_at.desc(), UserCoupon.id.desc()).limit(200))).all()
    return [_coupon_response(coupon) for coupon in coupons]


@router.get("/coupon-center", response_model=list[CouponCenterItem], summary="领券中心")
async def coupon_center(current_user: CurrentUser, db: DatabaseSession) -> list[CouponCenterItem]:
    templates = (
        await db.execute(
            select(CouponTemplate)
            .where(CouponTemplate.claimable.is_(True), CouponTemplate.is_active.is_(True))
            .order_by(CouponTemplate.discount_amount.desc(), CouponTemplate.id.desc())
        )
    ).scalars().all()
    claimed = dict(
        (
            await db.execute(
                select(UserCoupon.template_id, func.count(UserCoupon.id))
                .where(UserCoupon.user_id == current_user.id)
                .group_by(UserCoupon.template_id)
            )
        ).all()
    )
    return [
        CouponCenterItem(
            template_id=template.id,
            name=template.name,
            discount_amount=template.discount_amount,
            min_order_amount=template.min_order_amount,
            scope=template.scope,
            first_order_only=template.first_order_only,
            valid_days=template.valid_days,
            remaining=None if template.total_quantity is None else max(template.total_quantity - template.issued_count, 0),
            claimed=int(claimed.get(template.id, 0)),
            per_user_limit=template.per_user_limit,
        )
        for template in templates
    ]


@router.post("/coupon-center/{template_id}/claim", response_model=UserCouponResponse, summary="领取优惠券")
async def claim_coupon(template_id: int, current_user: CurrentUser, db: DatabaseSession) -> UserCouponResponse:
    coupon = await marketing_service.claim(db, current_user, template_id)
    return _coupon_response(coupon)


@router.get("/checkout-coupons", response_model=list[CheckoutCoupon], summary="下单可选的优惠券")
async def checkout_coupons(
    current_user: CurrentUser,
    db: DatabaseSession,
    scope: Literal["PRODUCT", "CUSTOM", "SERVICE"],
    total: Decimal = Query(ge=0, le=10_000_000, description="托管总额（不含优惠）"),
) -> list[CheckoutCoupon]:
    items = await marketing_service.list_for_checkout(db, current_user, scope=scope, total=total)
    return [
        CheckoutCoupon(
            **_coupon_response(item["coupon"]).model_dump(),
            usable=item["usable"],
            reason=item["reason"],
            discount=item["discount"],
        )
        for item in items
    ]


@router.get("/invite", response_model=InviteInfoResponse, summary="我的邀请")
async def my_invite(current_user: CurrentUser, db: DatabaseSession) -> InviteInfoResponse:
    code = await marketing_service.ensure_invite_code(db, current_user)
    summary = await marketing_service.invite_summary(db, current_user)
    templates = (
        await db.execute(
            select(CouponTemplate).where(
                CouponTemplate.is_active.is_(True),
                CouponTemplate.auto_issue.in_((AUTO_INVITE_INVITER, AUTO_INVITE_INVITEE)),
            )
        )
    ).scalars().all()
    return InviteInfoResponse(
        code=code,
        invited=summary["invited"],
        rewarded=summary["rewarded"],
        inviter_rewards=[_reward_label(t) for t in templates if t.auto_issue == AUTO_INVITE_INVITER],
        invitee_rewards=[_reward_label(t) for t in templates if t.auto_issue == AUTO_INVITE_INVITEE],
    )


# ── 后台 ──────────────────────────────────────────────────────────────────


async def _template_response(db, template: CouponTemplate, stats: dict | None = None) -> CouponTemplateResponse:
    stats = stats if stats is not None else await marketing_service.template_stats(db)
    return CouponTemplateResponse.model_validate(template).model_copy(
        update={"used_count": stats.get(template.id, {}).get("used", 0)}
    )


@admin_router.get("/templates", response_model=list[CouponTemplateResponse], summary="优惠券模板")
async def list_templates(db: DatabaseSession, _admin: AdminUser) -> list[CouponTemplateResponse]:
    templates = (
        await db.execute(select(CouponTemplate).order_by(CouponTemplate.is_active.desc(), CouponTemplate.id.desc()))
    ).scalars().all()
    stats = await marketing_service.template_stats(db)
    return [await _template_response(db, template, stats) for template in templates]


@admin_router.post(
    "/templates", response_model=CouponTemplateResponse, status_code=status.HTTP_201_CREATED, summary="新建优惠券模板"
)
async def create_template(payload: CouponTemplatePayload, db: DatabaseSession, _admin: AdminUser):
    template = CouponTemplate(**payload.model_dump())
    db.add(template)
    await db.flush()
    await db.refresh(template)
    return await _template_response(db, template)


@admin_router.put("/templates/{template_id}", response_model=CouponTemplateResponse, summary="修改优惠券模板")
async def update_template(template_id: int, payload: CouponTemplatePayload, db: DatabaseSession, _admin: AdminUser):
    template = await db.get(CouponTemplate, template_id)
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="模板不存在")
    if payload.total_quantity is not None and payload.total_quantity < template.issued_count:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"总量不能少于已发放的 {template.issued_count} 张")
    for key, value in payload.model_dump().items():
        setattr(template, key, value)
    await db.flush()
    await db.refresh(template)
    return await _template_response(db, template)


@admin_router.post("/templates/{template_id}/grant", response_model=UserCouponResponse, summary="手动发券给用户")
async def grant_coupon(template_id: int, payload: GrantRequest, db: DatabaseSession, _admin: AdminUser):
    template = await db.get(CouponTemplate, template_id)
    if template is None or not template.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="模板不存在或已停用")
    if payload.user_id:
        user = await db.get(User, payload.user_id)
    else:
        user = (
            await db.execute(select(User).where(User.email == payload.email.strip()))
        ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="用户不存在")
    # 后台发放不受「每人限领」约束，但仍受总量上限
    coupon = await marketing_service.issue_from_template(db, user.id, template, source="ADMIN", enforce_limits=False)
    if coupon is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="该券已发完")
    return _coupon_response(coupon)


@admin_router.get("/overview", response_model=MarketingOverview, summary="营销概览")
async def marketing_overview(db: DatabaseSession, _admin: AdminUser) -> MarketingOverview:
    issued = (await db.execute(select(func.count(UserCoupon.id)))).scalar() or 0
    used = (await db.execute(select(func.count(UserCoupon.id)).where(UserCoupon.status == STATUS_USED))).scalar() or 0
    subsidy = (
        await db.execute(
            select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
                WalletTransaction.type.in_(
                    (WalletTransactionType.COUPON_SUBSIDY, WalletTransactionType.COUPON_SUBSIDY_REVERSAL)
                )
            )
        )
    ).scalar()
    from app.models.platform_income import PlatformIncome
    recovered = await db.scalar(select(func.sum(PlatformIncome.amount)).where(
        PlatformIncome.source.in_(("AFTERSALE_SUBSIDY_RECOVERY", "INVITE_REWARD_RECOVERY", "INVITE_REWARD_RECOVERY_REVERSAL"))))
    subsidy = Decimal(str(subsidy or 0)) - Decimal(str(recovered or 0))
    invited = (await db.execute(select(func.count(User.id)).where(User.invited_by_id.is_not(None)))).scalar() or 0
    rewards = (await db.execute(select(func.count(InviteReward.id)))).scalar() or 0
    return MarketingOverview(
        issued=int(issued),
        used=int(used),
        subsidy_total=Decimal(str(subsidy or 0)).quantize(Decimal("0.01")),
        invited_users=int(invited),
        invite_rewards=int(rewards),
    )


__all__ = ["router", "admin_router", "STATUS_UNUSED"]


@admin_router.get("/settings", response_model=MarketingSettingPayload)
async def get_marketing_policy(db: DatabaseSession, _admin: AdminUser):
    return await marketing_service.get_marketing_setting(db)


@admin_router.put("/settings", response_model=MarketingSettingPayload)
async def update_marketing_policy(payload: MarketingSettingPayload, db: DatabaseSession, _admin: AdminUser):
    policy = await marketing_service.get_marketing_setting(db)
    for key, value in payload.model_dump().items():
        setattr(policy, key, value)
    await db.flush()
    return policy


@admin_router.get("/invite-rewards", response_model=list[InviteRewardResponse])
async def list_invite_rewards(db: DatabaseSession, _admin: AdminUser,
                              page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)):
    return list((await db.scalars(select(InviteReward).order_by(InviteReward.id.desc())
                                  .offset((page-1)*page_size).limit(page_size))).all())
