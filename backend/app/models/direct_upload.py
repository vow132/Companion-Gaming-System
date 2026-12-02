"""Durable reservations and encrypted cleanup destinations for browser uploads."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class UploadTarget(Base):
    __tablename__ = "upload_targets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    encrypted_config: Mapped[str] = mapped_column(Text, nullable=False)
    # Retained across credential/bucket switches so late PUTs and legacy orphan
    # objects remain discoverable. Never contains a plaintext credential.
    scan_marker: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    scan_version_marker: Mapped[str] = mapped_column(String(1024), default="", nullable=False)


class DirectUpload(Base):
    __tablename__ = "direct_uploads"
    __table_args__ = (
        Index("ix_direct_upload_user", "user_id"),
        Index("ix_direct_upload_cleanup", "cleanup_after"),
    )

    object_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    order_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(ForeignKey("upload_targets.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    cleanup_after: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    committed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
