"""
User and authentication schemas module.
Pydantic models for user-related API request/response validation.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_serializer, field_validator

from app.schemas.serializers import AvatarUrl
from app.schemas.booster_profile import PublicProfileDetails
from app.models.user import UserRole
from app.schemas.serializers import serialize_datetime_utc

# =============================================================================
# INPUT SCHEMAS (Request Bodies)
# =============================================================================

def validate_new_password_strength(
    v: str,
    *,
    min_length_message: str = "密码长度至少8位",
    uppercase_message: str = "密码须包含至少一个大写字母",
    digit_message: str = "密码须包含至少一个数字",
) -> str:
    """新密码统一校验（注册/改密/重置共用，保留各处原有错误文案）。

    bcrypt 只用前 72 字节，此前超长密码被静默截断（24 个以上汉字即
    触发），用户以为长密码生效；现在明确拒绝。控制字符（含空字节）
    同样拒绝，空字节会让 bcrypt 抛错变 500。存量密码的登录/校验不走
    这里，截断兼容保留，老用户不受影响。
    """
    if len(v) < 8:
        raise ValueError(min_length_message)
    if not any(c.isupper() for c in v):
        raise ValueError(uppercase_message)
    if not any(c.isdigit() for c in v):
        raise ValueError(digit_message)
    if any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("密码不能包含控制字符")
    if len(v.encode("utf-8")) > 72:
        raise ValueError("密码过长，最多 72 字节（约 24 个汉字）")
    return v


class UserRegister(BaseModel):
    """Schema for user registration."""

    email: EmailStr = Field(
        ...,
        description="邮箱地址",
        examples=["user@example.com"],
    )

    username: str = Field(
        ...,
        min_length=2,
        max_length=50,
        description="用户名",
        examples=["玩家小明"],
    )

    password: str = Field(
        ...,
        min_length=8,
        max_length=100,
        description="密码（至少8位，须包含大写字母和数字）",
        examples=["SecurePass123"],
    )

    role: UserRole = Field(
        default=UserRole.USER,
        description="用户角色",
    )

    captcha_id: str | None = Field(
        default=None,
        description="图形验证码ID（后台关闭注册验证码时可不传）",
    )

    captcha_code: str | None = Field(
        default=None,
        min_length=1,
        max_length=10,
        description="图形验证码（后台关闭注册验证码时可不传）",
    )

    device_id: str | None = Field(
        default=None,
        max_length=64,
        description="客户端设备标识（同一浏览器复用，用于同时在线设备上限）",
    )

    email_code: str | None = Field(
        default=None,
        max_length=10,
        description="邮箱验证码（后台开启注册邮箱验证时必填）",
    )

    remember_device: bool = Field(
        default=False,
        description="N 天内免登录；false 时会话最多 24 小时",
    )

    invite_code: str | None = Field(
        default=None, max_length=16, description="邀请码（通过邀请链接注册时带上）"
    )

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        """Validate username format."""
        v = v.strip()
        if not v:
            raise ValueError("用户名不能为空")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        """Validate password strength."""
        return validate_new_password_strength(v)


class UserLogin(BaseModel):
    """Schema for user login."""

    email: EmailStr = Field(
        ...,
        description="邮箱地址",
        examples=["user@example.com"],
    )

    password: str = Field(
        ...,
        min_length=1,
        description="密码",
    )

    captcha_id: str | None = Field(default=None, max_length=64)
    captcha_code: str | None = Field(default=None, max_length=10)

    device_id: str | None = Field(
        default=None,
        max_length=64,
        description="客户端设备标识（同一浏览器复用，用于同时在线设备上限）",
    )

    remember_device: bool = Field(
        default=False,
        description="N 天内免登录；false 时会话最多 24 小时",
    )


class LoginChallengeResponse(BaseModel):
    """密码正确、但需要邮箱验证码时的登录响应（此时还没有签发令牌）。"""

    verification_required: Literal[True] = True
    challenge_token: str = Field(description="登录挑战令牌，提交验证码时带回")
    masked_email: str = Field(description="打码后的收件邮箱")
    resend_after: int = Field(description="多少秒后可以重发")
    expires_in: int = Field(description="挑战令牌有效期(秒)")


class LoginVerifyRequest(BaseModel):
    challenge_token: str = Field(..., min_length=1, max_length=2048)
    code: str = Field(..., min_length=1, max_length=10, description="邮箱验证码")
    device_id: str | None = Field(default=None, max_length=64)


class LoginResendRequest(BaseModel):
    challenge_token: str = Field(..., min_length=1, max_length=2048)


class EmailCodeRequest(BaseModel):
    """注册前获取邮箱验证码。"""

    email: EmailStr
    captcha_id: str | None = Field(default=None, max_length=64)
    captcha_code: str | None = Field(default=None, max_length=10)


class EmailCodeSentResponse(BaseModel):
    masked_email: str
    resend_after: int = Field(description="多少秒后可以重发")
    expires_in: int = Field(description="验证码有效期(秒)")


class UserUpdate(BaseModel):
    """Schema for updating user profile."""

    username: str | None = Field(
        default=None,
        min_length=2,
        max_length=50,
        description="用户名",
    )

    avatar_url: str | None = Field(
        default=None,
        max_length=500,
        description="头像URL",
    )

    phone: str | None = Field(
        default=None,
        max_length=20,
        description="手机号",
    )

    bio: str | None = Field(
        default=None,
        max_length=500,
        description="个人简介",
    )

    @field_validator("username")
    @classmethod
    def strip_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if len(value) < 2:
            raise ValueError("用户名至少需要两个非空白字符")
        return value

    @field_validator("avatar_url")
    @classmethod
    def owned_avatar(cls, value: str | None) -> str | None:
        from app.core.avatar import validate_avatar_write
        return validate_avatar_write(value)


class PasswordChange(BaseModel):
    """Schema for changing password."""

    current_password: str = Field(
        ...,
        min_length=1,
        description="当前密码",
    )

    new_password: str = Field(
        ...,
        min_length=8,
        max_length=100,
        description="新密码（至少8位，须包含大写字母和数字）",
    )

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        """Validate new password strength."""
        return validate_new_password_strength(
            v,
            min_length_message="新密码长度至少8位",
            uppercase_message="新密码须包含至少一个大写字母",
            digit_message="新密码须包含至少一个数字",
        )


class PasswordResetRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=1, max_length=10)
    new_password: str = Field(min_length=8, max_length=100)

    @field_validator("new_password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return PasswordChange.validate_new_password(value)


# =============================================================================
# OUTPUT SCHEMAS (Response Bodies)
# =============================================================================

class UserResponse(PublicProfileDetails):
    """User response schema."""

    id: int = Field(description="用户ID")
    email: str = Field(description="邮箱地址")
    username: str = Field(description="用户名")
    role: UserRole = Field(description="用户角色（非管理员均显示为打手）")
    display_role: UserRole = Field(description="前端展示角色")
    admin_role: str = "OPERATOR"
    is_active: bool = Field(description="是否激活")
    is_verified: bool = Field(description="是否验证")
    can_publish: bool = Field(default=True, description="是否已开通发单权限（can_publish）")
    publish_banned: bool = Field(
        default=False,
        description="是否被明确封禁发单（任何模式下都不能发单或自助申请）",
    )
    can_publish_effective: bool | None = Field(
        default=None,
        description="当前实际能否发单（服务端按全站发单权限开关与封禁状态计算）",
    )
    can_accept: bool = Field(default=True, description="是否可以接单")
    gender: str | None = Field(default=None, description="性别 MALE/FEMALE")
    booster_level: str = Field(default="NORMAL", description="打手等级 NORMAL/ACE")
    work_status: str = Field(default="AVAILABLE", description="接单状态 AVAILABLE/BUSY/RESTING")
    avatar_url: AvatarUrl = Field(default=None, description="头像URL")
    phone: str | None = Field(default=None, description="手机号")
    bio: str | None = Field(default=None, description="个人简介")
    created_at: datetime = Field(description="注册时间")
    username_changed_at: datetime | None = Field(
        default=None,
        description="上次修改用户名的时间（普通用户 90 天内仅可自助修改一次）",
    )

    @field_serializer("created_at", "username_changed_at")
    def serialize_dt(self, value: datetime | None) -> str | None:
        return serialize_datetime_utc(value)

    @field_serializer("role")
    def serialize_role(self, role: UserRole) -> str:
        """Return the real role: USER=老板, BOOSTER=打手, ADMIN=管理员."""
        return role.value

    @field_serializer("display_role")
    def serialize_display_role(self, role: UserRole) -> str:
        return role.value

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "email": "user@example.com",
                "username": "玩家小明",
                "role": "USER",
                "is_active": True,
                "is_verified": False,
                "avatar_url": None,
                "phone": None,
                "bio": None,
                "created_at": "2024-01-01T00:00:00",
            }
        }
    )


class BoosterProfileResponse(BaseModel):
    """Public booster profile with reputation data."""

    id: int = Field(description="用户ID")
    username: str = Field(description="用户名")
    avatar_url: AvatarUrl = Field(default=None, description="头像URL")
    bio: str | None = Field(default=None, description="个人简介")
    created_at: datetime = Field(description="注册时间")

    credit_score: int = Field(description="信誉分")
    credit_level: str = Field(description="信誉等级")
    total_completed: int = Field(description="完成订单数")
    total_disputed: int = Field(description="争议次数")
    completion_rate: float = Field(description="完成率")
    avg_rating: float = Field(description="平均评分")
    avg_response_minutes: int = Field(description="平均响应时间(分钟)")
    # User.badge_tags 是可空 JSON 列：未重算过徽章的用户该列为 NULL，
    # 直接按 list[str] 校验会 500，因此声明为可空 + 空列表兜底，
    # 并用 before-validator 保证响应恒为 list。
    badge_tags: list[str] | None = Field(default_factory=list, description="标签徽章")

    @field_validator("badge_tags", mode="before")
    @classmethod
    def _coerce_badge_tags(cls, value: list[str] | None) -> list[str]:
        return value if value is not None else []

    @field_serializer("created_at")
    def serialize_dt(self, value: datetime | None) -> str | None:
        return serialize_datetime_utc(value)

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    """JWT token response schema."""

    access_token: str = Field(description="访问令牌")
    refresh_token: str = Field(description="刷新令牌")
    token_type: str = Field(default="bearer", description="令牌类型")
    expires_in: int = Field(description="过期时间(秒)")
    user: UserResponse = Field(description="用户信息")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                "token_type": "bearer",
                "expires_in": 1800,
                "user": {
                    "id": 1,
                    "email": "user@example.com",
                    "username": "玩家小明",
                    "role": "USER",
                    "is_active": True,
                    "is_verified": False,
                    "avatar_url": None,
                    "phone": None,
                    "bio": None,
                    "created_at": "2024-01-01T00:00:00",
                },
            }
        }
    )


class TokenRefresh(BaseModel):
    """Schema for refreshing access token."""

    refresh_token: str = Field(
        ...,
        description="刷新令牌",
    )


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str = Field(description="消息内容")
    success: bool = Field(default=True, description="是否成功")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "message": "操作成功",
                "success": True,
            }
        }
    )
