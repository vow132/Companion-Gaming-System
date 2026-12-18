"""Independent balance tips, retained separately from order settlement/refunds."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OrderTip(Base):
    __tablename__ = "order_tips"
    __table_args__ = (
        UniqueConstraint("sender_id", "idempotency_key", name="uq_order_tip_sender_key"),
        CheckConstraint("amount >= 0.01 AND amount <= 500", name="ck_order_tip_amount"),
        CheckConstraint("service_fee = 0", name="ck_order_tip_zero_fee"),
        CheckConstraint("sender_id <> recipient_id", name="ck_order_tip_not_self"),
        Index("ix_order_tip_order_created", "order_id", "created_at", "id"),
        Index("ix_order_tip_recipient_created", "recipient_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="NO ACTION"), nullable=False)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="NO ACTION"), nullable=False)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="NO ACTION"), nullable=False)
    sender_name: Mapped[str] = mapped_column(String(100), nullable=False)
    recipient_name: Mapped[str] = mapped_column(String(100), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    service_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0.00"
    )
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
