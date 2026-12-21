"""营销：优惠券、新人首单券、邀请返利（2026-11-29）。

资金口径见 ``app/services/marketing_service.py``：优惠金额由平台补贴进该单
托管（COUPON_SUBSIDY，只加冻结），老板只付差价；取消 / 退款按比例收回补贴，
补贴永远不会变成老板可提现的余额。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base

# 适用范围
SCOPE_ALL = "ALL"
SCOPE_PRODUCT = "PRODUCT"   # 平台商品
SCOPE_SERVICE = "SERVICE"   # 达人服务卡下单
SCOPE_CUSTOM = "CUSTOM"     # 自定义发单
SCOPES = (SCOPE_ALL, SCOPE_PRODUCT, SCOPE_CUSTOM, SCOPE_SERVICE)

# 自动发放时机
AUTO_NONE = "NONE"
AUTO_NEW_USER = "NEW_USER"              # 注册即送（新人券；配合 first_order_only = 首单立减）
AUTO_INVITE_INVITER = "INVITE_INVITER"  # 被邀请人完成首单后，发给邀请人
AUTO_INVITE_INVITEE = "INVITE_INVITEE"  # 通过邀请链接注册时，额外发给被邀请人
AUTO_ISSUE = (AUTO_NONE, AUTO_NEW_USER, AUTO_INVITE_INVITER, AUTO_INVITE_INVITEE)

STATUS_UNUSED = "UNUSED"
STATUS_USED = "USED"
STATUS_REVOKED = "REVOKED"


class MarketingSetting(Base):
    __tablename__ = "marketing_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1, autoincrement=False)
    invite_min_paid: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("20"), server_default="20")
    block_shared_device: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    block_shared_ip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


class CouponTemplate(Base):
    __tablename__ = "coupon_templates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    # 满多少可用（订单托管总额，不含优惠）；0 = 无门槛
    min_order_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"), server_default="0")
    valid_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7, server_default="7")
    scope: Mapped[str] = mapped_column(String(10), nullable=False, default=SCOPE_ALL, server_default=SCOPE_ALL)
    # 发放总量上限；NULL = 不限
    total_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    issued_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    per_user_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # 出现在领券中心，用户可自助领取
    claimable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    auto_issue: Mapped[str] = mapped_column(String(20), nullable=False, default=AUTO_NONE, server_default=AUTO_NONE)
    # 仅限首单（该用户还没有发过 / 买过任何未取消的订单）
    first_order_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=func.now(), server_default=func.now())


class UserCoupon(Base):
    __tablename__ = "user_coupons"
    __table_args__ = (
        Index("ix_user_coupons_user_status_expires", "user_id", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("coupon_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 发放时快照：后台之后改模板不影响已发出的券
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    min_order_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"), server_default="0")
    scope: Mapped[str] = mapped_column(String(10), nullable=False, default=SCOPE_ALL, server_default=SCOPE_ALL)
    first_order_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=STATUS_UNUSED, server_default=STATUS_UNUSED)
    # CLAIM 自助领取 / NEW_USER / INVITE / ADMIN 后台发放
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=func.now(), server_default=func.now())


class InviteReward(Base):
    """被邀请人首单完成后给邀请人的返利记录：一个被邀请人只返一次。"""

    __tablename__ = "invite_rewards"
    __table_args__ = (UniqueConstraint("invitee_id", name="uq_invite_rewards_invitee"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    inviter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    invitee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    coupons_issued: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    coupon_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    risk_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    recovery_due: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"), server_default="0")
    recovery_collected: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"), server_default="0")
    min_paid_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("20"), server_default="20")
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, default=func.now(), server_default=func.now())
