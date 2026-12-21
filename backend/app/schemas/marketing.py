"""营销接口的请求 / 响应模型。"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.schemas.serializers import serialize_datetime_utc

Scope = Literal["ALL", "PRODUCT", "CUSTOM", "SERVICE"]
AutoIssue = Literal["NONE", "NEW_USER", "INVITE_INVITER", "INVITE_INVITEE"]


class UserCouponResponse(BaseModel):
    id: int
    name: str
    discount_amount: Decimal
    min_order_amount: Decimal
    scope: str
    first_order_only: bool
    status: str = Field(description="UNUSED / USED / EXPIRED")
    source: str
    expires_at: datetime
    order_id: int | None = None
    used_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("expires_at", "used_at")
    def _dt(self, value: datetime | None) -> str | None:
        return serialize_datetime_utc(value)


class CheckoutCoupon(UserCouponResponse):
    usable: bool
    reason: str | None = None
    discount: Decimal = Field(description="本单实际优惠（不可用时为 0）")


class CouponCenterItem(BaseModel):
    template_id: int
    name: str
    discount_amount: Decimal
    min_order_amount: Decimal
    scope: str
    first_order_only: bool
    valid_days: int
    remaining: int | None = Field(description="剩余可领总量；None = 不限")
    claimed: int = Field(description="我已领张数")
    per_user_limit: int


class InviteInfoResponse(BaseModel):
    code: str
    invited: int
    rewarded: int
    inviter_rewards: list[str] = Field(description="被邀请人完成首单后我能拿到的券")
    invitee_rewards: list[str] = Field(description="通过我的链接注册的新用户额外拿到的券")


class CouponTemplatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    discount_amount: Decimal = Field(gt=0, le=100000)
    min_order_amount: Decimal = Field(default=Decimal("0"), ge=0, le=1000000)
    valid_days: int = Field(default=7, ge=1, le=3650)
    scope: Scope = "ALL"
    total_quantity: int | None = Field(default=None, ge=1, le=10_000_000)
    per_user_limit: int = Field(default=1, ge=1, le=100)
    claimable: bool = False
    auto_issue: AutoIssue = "NONE"
    first_order_only: bool = False
    is_active: bool = True

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _check_threshold(self) -> "CouponTemplatePayload":
        if self.min_order_amount and self.discount_amount > self.min_order_amount:
            raise ValueError("优惠金额不能大于使用门槛")
        return self


class CouponTemplateResponse(CouponTemplatePayload):
    id: int
    issued_count: int
    used_count: int = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    @field_serializer("created_at")
    def _dt(self, value: datetime) -> str | None:
        return serialize_datetime_utc(value)


class GrantRequest(BaseModel):
    user_id: int | None = Field(default=None, ge=1)
    email: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _one_target(self) -> "GrantRequest":
        if not self.user_id and not (self.email or "").strip():
            raise ValueError("请填写用户 ID 或邮箱")
        return self


class MarketingOverview(BaseModel):
    issued: int
    used: int
    subsidy_total: Decimal = Field(description="净补贴 = 补贴 - 收回")
    invited_users: int
    invite_rewards: int


class MarketingSettingPayload(BaseModel):
    invite_min_paid: Decimal = Field(default=Decimal("20"), gt=0, le=1000000)
    block_shared_device: bool = True
    block_shared_ip: bool = False

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class InviteRewardResponse(BaseModel):
    id: int
    inviter_id: int
    invitee_id: int
    order_id: int | None
    coupons_issued: int
    risk_reason: str | None
    revoked_at: datetime | None
    recovery_due: Decimal
    recovery_collected: Decimal

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("revoked_at")
    def _dt(self, value: datetime | None) -> str | None:
        return serialize_datetime_utc(value)
