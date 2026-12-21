"""Verified copy-only history archives; live financial ledgers remain authoritative."""

from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Index, Integer, String, Table, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ArchiveBatch(Base):
    __tablename__ = "archive_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    source_table: Mapped[str] = mapped_column(String(64), nullable=False)
    cutoff: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    first_id: Mapped[int] = mapped_column(nullable=False)
    last_id: Mapped[int] = mapped_column(nullable=False)
    row_count: Mapped[int] = mapped_column(nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_total: Mapped[str] = mapped_column(String(64), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


ARCHIVES = {
    source: Table(
        f"{source}_archive", Base.metadata,
        Column("id", Integer, primary_key=True),
        Column("payload", JSON, nullable=False),
        Column("batch_id", String(32), nullable=False),
        Column("archived_at", DateTime, nullable=False, server_default=func.now()),
        Index(f"ix_{source}_archive_batch", "batch_id"),
    )
    for source in ("messages", "admin_audit_logs", "orders", "order_claims", "wallet_transactions")
}
