"""Moderation deletion waits for both storage copies before reporting success."""
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.db.session import wait_for_asset_io
from app.models.signed_url_cache import SignedUrlCache
from app.models.user import User, UserRole
from app.services import storage_service
from app.services.media_access import is_voice_key, voice_key_from_review_url
from app.services.url_signing import invalidate_exists_cache, key_from_url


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
    await db.execute(delete(SignedUrlCache).where(SignedUrlCache.object_key == expected_key))
    await db.flush()
    invalidate_exists_cache()
    return {"id": user.id, "voice_url": None, "voice_duration_seconds": None}
