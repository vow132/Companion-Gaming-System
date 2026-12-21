"""Independent review, private export and customer service configuration."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base


class AdminGovernanceSetting(Base):
    __tablename__ = "admin_governance_settings"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True, default=1, autoincrement=False)
    review_threshold: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("5000"), nullable=False)
    export_threshold: Mapped[int] = mapped_column(default=5000, nullable=False)
    reply_timeout_minutes: Mapped[int] = mapped_column(default=15, nullable=False)


class FundApproval(Base):
    __tablename__ = "fund_approvals"
    __table_args__ = (
        CheckConstraint("status IN ('PENDING','APPROVED','REJECTED')", name="valid_status"),
        CheckConstraint("reviewed_by IS NULL OR reviewed_by <> submitted_by", name="independent_reviewer"),
        Index("ix_fund_approvals_status_id", "status", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    active_key: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    target_id: Mapped[int] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    review_reason: Mapped[str | None] = mapped_column(String(500))
    transaction_id: Mapped[int | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=func.now(), nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(nullable=True)


class AdminExportJob(Base):
    __tablename__ = "admin_export_jobs"
    __table_args__ = (Index("ix_admin_export_jobs_status_id", "status", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    filters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    max_id: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(255))
    filename: Mapped[str | None] = mapped_column(String(100))
    row_count: Mapped[int] = mapped_column(default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)


class SupportReplyTemplate(Base):
    __tablename__ = "support_reply_templates"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
