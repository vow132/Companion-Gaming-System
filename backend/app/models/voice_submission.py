"""Immutable voice versions and complete onboarding application snapshots."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base


class VoiceSubmission(Base):
    __tablename__ = "voice_submissions"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (UniqueConstraint("user_id", "version"), Index("ix_voice_review_queue", "purpose", "status", "created_at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column()
    purpose: Mapped[str] = mapped_column(String(20), default="PROFILE", server_default="PROFILE")
    application_version: Mapped[int | None] = mapped_column()
    url: Mapped[str] = mapped_column(String(500), unique=True)
    duration_ms: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(20), default="PENDING", server_default="PENDING")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=func.now())


class BoosterApplicationHistory(Base):
    __tablename__ = "booster_application_history"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (UniqueConstraint("user_id", "version"), Index("ix_booster_application_history_queue", "status", "created_at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column()
    snapshot: Mapped[dict] = mapped_column(JSON)
    proof_url: Mapped[str | None] = mapped_column(String(500))
    voice_submission_id: Mapped[int | None] = mapped_column(ForeignKey("voice_submissions.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="PENDING", server_default="PENDING")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), default=func.now())
