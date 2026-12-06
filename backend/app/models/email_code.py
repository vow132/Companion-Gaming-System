"""邮箱验证码（注册 / 登录二次验证）。

只存验证码的 HMAC 摘要，不存明文；校验失败次数、过期、一次性消费都在库里
记录，多 worker / 多副本天然一致，不依赖 Redis。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EmailCodeLock(Base):
    """Durable lock row also serializes the first code for an unregistered email."""

    __tablename__ = "email_code_locks"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    touched_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class EmailCode(Base):
    __tablename__ = "email_codes"
    __table_args__ = (
        Index("ix_email_codes_email_purpose_created", "email", "purpose", "created_at"),
        Index("ix_email_codes_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    # register / login
    purpose: Mapped[str] = mapped_column(String(20), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 登录二次验证：绑定到本次登录挑战，换一个挑战拿不到这条验证码
    challenge_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer(), nullable=False, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
