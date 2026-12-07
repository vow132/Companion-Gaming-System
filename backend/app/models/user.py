"""
User model module.
Defines the User entity with authentication and role management.
"""

from datetime import datetime
from enum import Enum as PyEnum
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.order import Order


class UserRole(str, PyEnum):
    """
    Enumeration of user roles in the platform.
    Inherits from str for JSON serialization compatibility.
    """

    USER = "USER"           # Regular customer who places orders
    BOOSTER = "BOOSTER"     # Service provider who fulfills orders
    ADMIN = "ADMIN"         # Platform administrator


# 老板端拆分（2026-11-29）：只有打手（BOOSTER）能看公开大厅、接单。
BOOSTER_ONLY_DETAIL = "只有打手可以接单，请先申请入驻成为打手"
HALL_FORBIDDEN_DETAIL = "订单大厅仅对打手开放，请先申请入驻成为打手"


class BoosterApplicationStatus(str, PyEnum):
    """Status for a normal user's booster application."""

    NONE = "NONE"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class User(Base):
    """
    User model representing all platform users.

    Supports three roles:
    - USER: Customers who create boosting orders
    - BOOSTER: Professionals who complete boosting orders
    - ADMIN: Platform administrators with full access
    """

    __tablename__ = "users"

    # Primary key
    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
        index=True,
    )

    # Authentication fields
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # Profile fields. username is unique so it cannot be used to
    # impersonate another account (system messages render by username).
    username: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
    )

    # Role management
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role_enum",
            values_callable=lambda x: [e.value for e in x],
        ),
        default=UserRole.USER,
        nullable=False,
        index=True,
    )

    # 会话版本号：签发的每个 access/refresh 令牌都带当前值，校验时与之比对。
    # ADMIN 的岗位权限单独存储，避免改变老板/打手工作流中的角色语义。
    admin_role: Mapped[str] = mapped_column(
        String(20), default="OPERATOR", server_default="OPERATOR", nullable=False
    )
    profile_hidden: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    voice_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    voice_duration_ms: Mapped[int | None] = mapped_column(nullable=True)
    heroes: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=list)
    rank_tags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=list)
    regular_hours: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True, default=list)

    @property
    def voice_duration_seconds(self) -> float | None:
        return self.voice_duration_ms / 1000 if self.voice_duration_ms is not None else None

    # 改密码或管理员重置密码时自增，此前的令牌立即全部作废——只改
    # hashed_password 不会影响已发出的 JWT（refresh 还能无限续期 7 天，
    # 等于旧登录永不过期），必须靠这个版本号才能真正踢下线。
    token_version: Mapped[int] = mapped_column(
        default=0,
        server_default="0",
        nullable=False,
    )

    # Account status
    is_active: Mapped[bool] = mapped_column(
        default=True,
        nullable=False,
    )

    # Per-action restrictions, decoupled from global is_active ban.
    can_publish: Mapped[bool] = mapped_column(
        default=True,
        nullable=False,
    )

    # 明确封禁发单（2026-11-12）：与「未开通发单权限」解耦。
    # true 时无论全站总开关是否开放、can_publish 是否为 true 都不能发单，
    # 也不能自助申请发单权限；只有管理员解除封禁后才能恢复。
    publish_banned: Mapped[bool] = mapped_column(
        Boolean(),
        nullable=False,
        default=False,
        server_default="0",
    )

    can_accept: Mapped[bool] = mapped_column(
        default=True,
        nullable=False,
    )

    is_verified: Mapped[bool] = mapped_column(
        default=False,
        nullable=False,
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        default=func.now(),
        server_default=func.now(),
        nullable=False,
    )

    # 邀请（2026-11-29）：邀请码懒生成；被邀请人记录邀请人，用于首单返利
    invite_code: Mapped[str | None] = mapped_column(String(16), nullable=True, unique=True)
    invited_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Optional profile fields
    avatar_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    phone: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    bio: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # 打手资料（老板端达人页展示，2026-11-29）
    # gender: MALE / FEMALE，NULL=未填
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # booster_level: BoosterLevel（NORMAL 普通 / ACE 王牌），由管理员设置
    booster_level: Mapped[str] = mapped_column(
        String(20), default="NORMAL", server_default="NORMAL", nullable=False
    )
    # 新单广播「全部已读」游标：ID 不大于它的公开新单广播视为已读
    #（用自增 ID 而不是时间：同一秒内新发的广播不会被误标已读）
    broadcast_read_cursor: Mapped[int | None] = mapped_column(nullable=True)
    # work_status: AVAILABLE 可接单 / BUSY 忙碌 / RESTING 休息，由打手自己切换
    work_status: Mapped[str] = mapped_column(
        String(20), default="AVAILABLE", server_default="AVAILABLE", nullable=False, index=True
    )

    # Booster application workflow
    booster_application_version: Mapped[int] = mapped_column(default=0, server_default="0")
    booster_application_status: Mapped[BoosterApplicationStatus] = mapped_column(
        Enum(
            BoosterApplicationStatus,
            name="booster_application_status_enum",
            values_callable=lambda x: [e.value for e in x],
        ),
        default=BoosterApplicationStatus.NONE,
        nullable=False,
        index=True,
    )

    booster_application_game: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    booster_application_current_rank: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    booster_application_target_rank: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    booster_application_proof_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    booster_application_note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    booster_quota: Mapped[int] = mapped_column(
        default=0,
        nullable=False,
    )

    reviewed_by_admin_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )

    # 上次修改用户名的时间（naive UTC）：普通用户 90 天内仅可自助改名一次，
    # 管理员在后台改名不受限。NULL 表示从未改过，首次改名不受限。
    username_changed_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )

    review_note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Reputation / credit system (boosters only)
    credit_score: Mapped[int] = mapped_column(
        default=100,
        nullable=False,
    )

    credit_level: Mapped[str] = mapped_column(
        String(20),
        default="bronze",
        nullable=False,
    )

    total_completed: Mapped[int] = mapped_column(
        default=0,
        nullable=False,
    )

    total_disputed: Mapped[int] = mapped_column(
        default=0,
        nullable=False,
    )

    completion_rate: Mapped[float] = mapped_column(
        Numeric(precision=5, scale=2),
        default=0.0,
        nullable=False,
    )

    avg_rating: Mapped[float] = mapped_column(
        Numeric(precision=3, scale=2),
        default=0.0,
        nullable=False,
    )

    avg_response_minutes: Mapped[int] = mapped_column(
        default=0,
        nullable=False,
    )

    badge_tags: Mapped[list[str] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Relationships
    # 历史订单关系默认不加载（noload）：selectin 会让每个认证请求都隐式拉取
    # 该用户全部订单（每条还带 4 重 joined JOIN），是全站查询放大的根源。
    # 需要时在查询处显式 selectinload。
    # Orders created by this user (as customer)
    orders_as_customer: Mapped[list["Order"]] = relationship(
        "Order",
        back_populates="user",
        foreign_keys="Order.user_id",
        lazy="noload",
        cascade="save-update, merge",
    )

    # Orders assigned to this user (as booster)
    orders_as_booster: Mapped[list["Order"]] = relationship(
        "Order",
        back_populates="booster",
        foreign_keys="Order.booster_id",
        lazy="noload",
    )

    @property
    def display_role(self) -> UserRole:
        """Effective role shown to users and the client UI.

        2026-11-29 老板端拆分：USER=老板（只下单），BOOSTER=打手（经管理员
        审核或手动升级），ADMIN=管理员。三种角色原样展示，不再把 USER
        映射成 BOOSTER。
        """
        return self.role

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email={self.email!r}, role={self.role.value})>"
