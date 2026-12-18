"""Serialize and retain each applicant's isolated proof and trial recording."""
from sqlalchemy import select

from app.models.user import User
from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
from app.schemas.serializers import serialize_datetime_utc
from app.services import storage_service
from app.services.url_signing import key_from_url


async def remove_unreferenced_proof(url, user_id, config):
    from app.db.session import async_session_factory
    key = key_from_url(url)
    if not key or not key.startswith(f"booster-proof-{user_id}-"):
        return
    async with async_session_factory() as db:
        await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
        if await db.scalar(select(BoosterApplicationHistory.id).where(BoosterApplicationHistory.proof_url == url).limit(1)) is not None:
            return
        if await db.scalar(select(User.id).where(User.id == user_id, User.booster_application_proof_url == url)) is not None:
            return
        try:
            await storage_service.delete_for_config(key, config)
        finally:
            await storage_service.delete_local(key)


async def application_payload(db, row, user):
    from app.services.media_access import voice_review_url
    voice = await db.get(VoiceSubmission, row.voice_submission_id) if row.voice_submission_id else None
    trial_url = voice_review_url(key_from_url(voice.url), history=True) if voice and voice.status != "DELETED" else None
    return {"id": row.id, "user_id": row.user_id, "version": row.version,
        "username": row.snapshot.get("username", user.username), "email": row.snapshot.get("email", user.email),
        "role": user.role.value, "status": row.status, **{name: row.snapshot.get(name) for name in
            ("game_name", "current_rank", "target_rank", "note")}, "heroes": row.snapshot.get("heroes") or [],
        "rank_tags": row.snapshot.get("rank_tags") or [], "snapshot": row.snapshot,
        "proof_url": row.proof_url, "trial_voice_url": trial_url,
        "trial_voice_duration_seconds": voice.duration_ms / 1000 if voice else None,
        "booster_quota": user.booster_quota, "review_note": row.review_note,
        "reviewed_by_admin_id": row.reviewed_by_admin_id, "reviewed_at": serialize_datetime_utc(row.reviewed_at),
        "created_at": serialize_datetime_utc(row.created_at)}
