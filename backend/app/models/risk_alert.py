"""Persistent operational events and a serialized scanner configuration row."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OperationalSettings(Base):
    __tablename__ = "operational_settings"
    id: Mapped[int] = mapped_column(primary_key=True, default=1, autoincrement=False)
    unclaimed_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    unclaimed_minutes: Mapped[int] = mapped_column(nullable=False, default=10, server_default="10")
    risk_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    minimum_sample: Mapped[int] = mapped_column(nullable=False, default=10, server_default="10")
    cancellation_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("30"), server_default="30")
    refund_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("20"), server_default="20")
    dispute_count: Mapped[int] = mapped_column(nullable=False, default=3, server_default="3")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())


class RiskAlert(Base):
    __tablename__ = "risk_alerts"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_risk_alert_dedup"),
                      Index("ix_risk_alert_active_kind", "is_active", "kind"),
                      Index("ix_risk_alert_status_kind", "status", "kind"))
    id: Mapped[int] = mapped_column(primary_key=True)
    dedup_key: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    subject_id: Mapped[int] = mapped_column(nullable=False, index=True)
    subject_role: Mapped[str] = mapped_column(String(20), nullable=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN", server_default="OPEN")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    episode: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    first_triggered_at: Mapped[datetime] = mapped_column(nullable=False)
    last_triggered_at: Mapped[datetime] = mapped_column(nullable=False)
    recovered_at: Mapped[datetime | None] = mapped_column()
    closed_at: Mapped[datetime | None] = mapped_column()
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RiskAlertAction(Base):
    __tablename__ = "risk_alert_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("risk_alerts.id", ondelete="CASCADE"), nullable=False, index=True)
    episode: Mapped[int] = mapped_column(nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str | None] = mapped_column(String(500))
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
