"""后台「邮件设置」（SMTP + 邮箱验证码开关）。

SMTP 密码只写不读：响应里只有 ``password_set``；更新时 ``password`` 传
None 表示保持原值，传空串表示清除。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_serializer, field_validator

from app.schemas.serializers import serialize_datetime_utc


class MailSettingsResponse(BaseModel):
    smtp_host: str | None
    smtp_port: int | None
    smtp_security: Literal["ssl", "starttls", "none"]
    smtp_username: str | None
    password_set: bool
    smtp_from_email: str | None
    smtp_from_name: str | None
    smtp_verified_at: datetime | None
    register_email_code_enabled: bool
    login_email_code_enabled: bool
    # 实际是否生效（开关打开且 SMTP 已测试成功）
    register_email_code_required: bool
    login_email_code_required: bool
    # 启用中、邮箱从未验证过的账号数（注册时没走邮箱验证码、也没用验证码登录过）。
    # 开启登录验证码后，这些账号必须能收到邮件才能登录。
    unverified_user_count: int = 0

    @field_serializer("smtp_verified_at")
    def serialize_dt(self, value: datetime | None) -> str | None:
        return serialize_datetime_utc(value)


class MailSettingsUpdate(BaseModel):
    smtp_host: str | None = Field(default=None, max_length=255)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_security: Literal["ssl", "starttls", "none"] = "ssl"
    smtp_username: str | None = Field(default=None, max_length=255)
    # None = 保持原密码；"" = 清除
    smtp_password: str | None = Field(default=None, max_length=255)
    smtp_from_email: EmailStr | None = None
    smtp_from_name: str | None = Field(default=None, max_length=100)
    register_email_code_enabled: bool = True
    login_email_code_enabled: bool = True

    @field_validator("smtp_host", "smtp_username", "smtp_from_name")
    @classmethod
    def strip_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("smtp_from_email", mode="before")
    @classmethod
    def blank_email(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("smtp_host")
    @classmethod
    def no_scheme(cls, value: str | None) -> str | None:
        if value and ("://" in value or "/" in value or " " in value):
            raise ValueError("SMTP 服务器只填主机名，例如 smtp.qq.com")
        return value


class MailTestResponse(BaseModel):
    message: str
    sent_to: str
    smtp_verified_at: datetime

    @field_serializer("smtp_verified_at")
    def serialize_dt(self, value: datetime) -> str | None:
        return serialize_datetime_utc(value)
