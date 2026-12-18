"""Remove public audio while retaining private application-history recordings."""
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.db.session import wait_for_asset_io
from app.models.signed_url_cache import SignedUrlCache
from app.models.user import User, UserRole
from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
from app.services import storage_service
from app.services.media_access import is_voice_key, voice_key_from_review_url
from app.services.url_signing import invalidate_exists_cache, key_from_url


def is_voice_moderator(user):
    return user is not None and user.role == UserRole.ADMIN and (user.admin_role or "OPERATOR") in ("SUPER_ADMIN", "OPERATOR")


async def review_voice(db, admin, submission_id, version, approve, reason):
    from app.core.post_commit import run_after_commit
    from app.services.voice_service import remove_old_voice, voice_submission_payload
    if not is_voice_moderator(admin):
        raise HTTPException(403, "只有运营审核者可以审核语音")
    if not reason or not reason.strip() or len(reason.strip()) > 500:
        raise HTTPException(400, "请填写500字以内的审核原因")
    initial = await db.get(VoiceSubmission, submission_id)
    if initial is None:
        raise HTTPException(404, "待审语音不存在")
    # The user lock is always first, matching upload/delete/application review.
    user = await db.scalar(select(User).where(User.id == initial.user_id).with_for_update().execution_options(populate_existing=True))
    row = await db.scalar(select(VoiceSubmission).where(VoiceSubmission.id == submission_id).with_for_update().execution_options(populate_existing=True))
    if row.version != version or row.status != "PENDING" or row.purpose != "PROFILE":
        raise HTTPException(409, "语音版本已变更或已处理，请刷新待审列表")
    if user is None or not user.is_active or user.role != UserRole.BOOSTER:
        raise HTTPException(409, "达人状态已变更，当前语音不可发布")
    old_url = user.voice_url
    row.status = "APPROVED" if approve else "REJECTED"
    row.review_note, row.reviewed_by_admin_id = reason.strip(), admin.id
    row.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    if approve:
        previous = (await db.scalars(select(VoiceSubmission).where(VoiceSubmission.user_id == user.id,
            VoiceSubmission.url == old_url, VoiceSubmission.purpose == "PROFILE", VoiceSubmission.status == "APPROVED"))).all()
        for old in previous:
            old.status = "SUPERSEDED"
        user.voice_url, user.voice_duration_ms = row.url, row.duration_ms
    await db.flush()
    cleanup = old_url if approve else row.url
    if cleanup and cleanup != user.voice_url:
        await run_after_commit(lambda: remove_old_voice(cleanup, user.id))
    if audit := db.info.get("admin_audit"):
        audit.reason = reason.strip()
    return voice_submission_payload(row)


async def remove_booster_voice(db, booster_id: int, expected_url: str) -> dict:
    expected_key = voice_key_from_review_url(expected_url)
    if not expected_key or not is_voice_key(expected_key) or not expected_key.startswith(f"voices/{booster_id}/"):
        raise HTTPException(400, "语音标识无效，请刷新巡检列表")
    user = await db.scalar(select(User).where(User.id == booster_id, User.role == UserRole.BOOSTER)
                           .with_for_update().execution_options(populate_existing=True))
    if user is None:
        raise HTTPException(404, "达人不存在")
    current_key = key_from_url(user.voice_url)
    if current_key and current_key != expected_key:
        raise HTTPException(409, "语音已更新，请刷新并试听后再处理")
    # A retry after a lost response may find the field already cleared. Purge the
    # same owned key again; never turn this into a deletion of a newer upload.
    if user.voice_url and current_key is None:
        raise HTTPException(409, "当前语音标识异常，请刷新巡检列表")
    history_reference = await db.scalar(select(BoosterApplicationHistory.id).join(
        VoiceSubmission, VoiceSubmission.id == BoosterApplicationHistory.voice_submission_id).where(
        BoosterApplicationHistory.user_id == booster_id, VoiceSubmission.user_id == booster_id,
        VoiceSubmission.purpose == "APPLICATION", VoiceSubmission.url == f"/uploads/{expected_key}").limit(1))
    if history_reference is not None:
        # Preserve the immutable private application record; clearing the public
        # pointer also revokes the old profile-preview capability immediately.
        user.voice_url = user.voice_duration_ms = None
        await db.execute(delete(SignedUrlCache).where(SignedUrlCache.object_key == expected_key))
        await db.flush()
        invalidate_exists_cache()
        return {"id": user.id, "voice_url": None, "voice_duration_seconds": None,
                "application_trial_retained": True, "message": "已移除公开语音，申请试音保留仅本人和审核者可见"}

    async def purge_copies():
        cloud = await storage_service.get_cos_config(db)
        try:
            if cloud is not None:
                await storage_service.delete_for_config(expected_key, cloud)
        finally:
            # Unlike best-effort background cleanup, local failure must surface.
            await storage_service.delete_for_config(expected_key, storage_service.StorageConfig(mode="LOCAL"))

    try:
        await wait_for_asset_io(purge_copies())
    except storage_service.StorageError as exc:
        raise HTTPException(503, "语音对象未能完整删除，请重试；未返回清除成功") from exc
    user.voice_url = user.voice_duration_ms = None
    rows = (await db.scalars(select(VoiceSubmission).where(VoiceSubmission.user_id == booster_id,
        VoiceSubmission.url == f"/uploads/{expected_key}"))).all()
    for row in rows:
        row.status = "DELETED"
    await db.execute(delete(SignedUrlCache).where(SignedUrlCache.object_key == expected_key))
    await db.flush()
    invalidate_exists_cache()
    return {"id": user.id, "voice_url": None, "voice_duration_seconds": None}
