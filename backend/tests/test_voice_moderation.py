"""Real HTTP/SQL moderation, revocable media access and both storage copies."""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db import session as db_module
from app.models.admin_audit import AdminAuditLog
from app.models.notification import UserPreference
from app.models.signed_url_cache import SignedUrlCache
from app.models.user import User, UserRole
from app.services import storage_service
from app.services.media_access import voice_review_url
from app.services.url_signing import authorize_url, key_from_url, resign_for_user, sign_urls_in_payload
from tests.conftest import auth_header


@pytest.fixture(autouse=True)
def voice_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    storage_service.invalidate_storage_config_cache()
    # Use the real /uploads proxy and the test directory, with no external COS.
    config = storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture")
    monkeypatch.setattr(storage_service, "peek_storage_config", lambda: config)

    async def read(key, _config):
        return await storage_service.read_local_bytes(key)

    monkeypatch.setattr(storage_service, "read_bytes_for_config", read)
    yield
    storage_service.invalidate_storage_config_cache()


async def _voice(db, booster_user, *, hidden=False, name="intro.mp3"):
    user = await db.get(User, booster_user["user"]["id"])
    user.voice_url = f"/uploads/voices/{user.id}/{name}"
    user.voice_duration_ms = 1234
    user.heroes, user.rank_tags = ["李白"], ["王者"]
    user.regular_hours = [{"weekday": 0, "start": "20:00", "end": "01:00"}]
    user.profile_hidden = hidden
    await db.commit()
    path = Path(settings.UPLOAD_DIR) / user.voice_url.removeprefix("/uploads/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"audio-fixture")
    return user.id, user.voice_url, path


async def _remove(client, admin_user, user_id, url, reason="巡检确认语音违规"):
    return await client.request("DELETE", f"/admin/moderation/boosters/{user_id}/voice",
                                headers=auth_header(admin_user),
                                json={"reason": reason, "expected_voice_url": url})


async def _media(client, url, method="GET"):
    return await client.request(method, "http://test" + url)


async def test_hidden_voice_can_be_reviewed_and_removed_without_erasing_profile(client, admin_user, booster_user, db_session):
    user_id, url, path = await _voice(db_session, booster_user, hidden=True)
    assert (await _media(client, url)).status_code == 404
    listed = await client.get("/admin/moderation/boosters", headers=auth_header(admin_user))
    entry = next(item for item in listed.json()["items"] if item["id"] == user_id)
    assert entry["heroes"] == ["李白"] and entry["rank_tags"] == ["王者"]
    assert entry["regular_hours"][0]["weekday"] == 0 and entry["voice_duration_seconds"] == 1.234
    assert "review_signature=" in entry["voice_url"]
    assert (await _media(client, entry["voice_url"])).status_code == 200
    removed = await _remove(client, admin_user, user_id, entry["voice_url"])
    assert removed.status_code == 200, removed.text
    assert removed.json()["voice_url"] is None and not path.exists()
    assert (await _media(client, entry["voice_url"])).status_code == 404
    await db_session.refresh(await db_session.get(User, user_id))
    user = await db_session.get(User, user_id)
    assert user.profile_hidden and user.heroes == ["李白"] and user.voice_url is None
    audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.path.endswith("/voice")).order_by(AdminAuditLog.id.desc()))
    assert audit.reason == "巡检确认语音违规" and audit.target_ids["booster_id"] == user_id
    assert any("voice_url" in change["fields"] for change in audit.changes)


@pytest.mark.parametrize("actor,role,expected", [("admin", "OPERATOR", 200), ("admin", "FINANCE", 403),
                                                ("admin", "UNKNOWN", 403), ("user", None, 403), ("anonymous", None, 401)])
async def test_voice_delete_enforces_admin_job(client, admin_user, registered_user, booster_user, db_session, actor, role, expected):
    user_id, url, path = await _voice(db_session, booster_user)
    if actor == "admin":
        user = await db_session.get(User, admin_user["user"]["id"])
        user.admin_role = role
        await db_session.commit()
    headers = auth_header(admin_user if actor == "admin" else registered_user) if actor != "anonymous" else {}
    result = await client.request("DELETE", f"/admin/moderation/boosters/{user_id}/voice", headers=headers,
                                  json={"reason": "已试听确认", "expected_voice_url": url})
    assert result.status_code == expected, result.text
    assert path.exists() is (expected != 200)


async def test_stale_or_other_owner_url_cannot_remove_new_voice(client, admin_user, booster_user, db_session):
    user_id, url, path = await _voice(db_session, booster_user, name="new.mp3")
    stale = f"/uploads/voices/{user_id}/old.wav"
    assert (await _remove(client, admin_user, user_id, stale)).status_code == 409
    assert (await _remove(client, admin_user, user_id, "/uploads/voices/999/other.mp3")).status_code == 400
    assert path.exists()
    assert (await _remove(client, admin_user, user_id, url, reason=" ")).status_code == 422
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200


async def test_cloud_failure_removes_local_copy_but_does_not_claim_success(client, admin_user, booster_user, db_session, monkeypatch):
    user_id, url, path = await _voice(db_session, booster_user)
    cloud = storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture")
    actual_delete = storage_service.delete_for_config
    calls = []
    fail = True

    async def cloud_config(_db):
        return cloud

    async def remove(key, config):
        calls.append((key, config.mode))
        if config.mode == "COS":
            if fail:
                raise storage_service.StorageError("cloud unavailable")
        else:
            await actual_delete(key, config)

    monkeypatch.setattr(storage_service, "get_cos_config", cloud_config)
    monkeypatch.setattr(storage_service, "delete_for_config", remove)
    result = await _remove(client, admin_user, user_id, url)
    assert result.status_code == 503 and not path.exists()
    user = await db_session.get(User, user_id)
    await db_session.refresh(user)
    assert user.voice_url == url
    fail = False
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200
    assert [mode for _, mode in calls] == ["COS", "LOCAL", "COS", "LOCAL"]


async def test_local_failure_is_reported_and_can_be_retried(client, admin_user, booster_user, db_session, monkeypatch):
    user_id, url, path = await _voice(db_session, booster_user)
    original = storage_service.delete_for_config

    async def fail(_key, _config):
        raise storage_service.StorageError("local unavailable")

    monkeypatch.setattr(storage_service, "delete_for_config", fail)
    assert (await _remove(client, admin_user, user_id, url)).status_code == 503
    assert path.exists()
    monkeypatch.setattr(storage_service, "delete_for_config", original)
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200


async def test_moderation_clears_only_selected_tags_and_records_reason(client, admin_user, booster_user, db_session):
    user_id, url, path = await _voice(db_session, booster_user)
    endpoint = f"/admin/moderation/boosters/{user_id}/details"
    result = await client.patch(endpoint, json={"heroes": [], "reason": "清除违规英雄标签"}, headers=auth_header(admin_user))
    assert result.status_code == 200, result.text
    assert result.json()["heroes"] == [] and result.json()["rank_tags"] == ["王者"]
    user = await db_session.get(User, user_id)
    await db_session.refresh(user)
    assert user.voice_url == url and path.exists() and not user.profile_hidden
    assert (await client.patch(endpoint, json={"reason": "no fields"}, headers=auth_header(admin_user))).status_code == 422
    assert (await client.patch(endpoint, json={"rank_tags": [], "reason": " "}, headers=auth_header(admin_user))).status_code == 422
    audit = await db_session.scalar(
        select(AdminAuditLog)
        .where(AdminAuditLog.path.endswith("/details"), AdminAuditLog.status_code == 200)
        .order_by(AdminAuditLog.id.desc())
    )
    assert audit.reason == "清除违规英雄标签"
    assert any("heroes" in change["fields"] for change in audit.changes)
    failed_audits = (
        await db_session.scalars(
            select(AdminAuditLog)
            .where(AdminAuditLog.path.endswith("/details"), AdminAuditLog.status_code != 200)
            .order_by(AdminAuditLog.id.desc())
        )
    ).all()
    assert [row.status_code for row in failed_audits] == [422, 422]


@pytest.mark.parametrize("restriction", ["hidden", "preference", "inactive", "demoted", "replaced"])
async def test_public_voice_access_uses_current_reference_and_profile_visibility(client, booster_user, db_session, restriction):
    user_id, url, path = await _voice(db_session, booster_user)
    before = await _media(client, url, "HEAD")
    assert before.status_code == 200 and before.headers["cache-control"] == "no-store"
    assert before.headers["content-length"] == str(len(path.read_bytes()))
    user = await db_session.get(User, user_id)
    if restriction == "hidden":
        user.profile_hidden = True
    elif restriction == "preference":
        db_session.add(UserPreference(user_id=user_id, profile_visible=False))
    elif restriction == "inactive":
        user.is_active = False
    elif restriction == "demoted":
        user.role = UserRole.USER
    else:
        user.voice_url = f"/uploads/voices/{user_id}/new.mp3"
    await db_session.commit()
    assert (await _media(client, url)).status_code == 404
    assert path.exists()  # Visibility changes do not silently destroy content.


async def test_owner_preview_expiry_tamper_and_replacement_are_enforced(client, booster_user, db_session, monkeypatch):
    user_id, url, _ = await _voice(db_session, booster_user, hidden=True)
    profile = await client.get("/auth/me", headers=auth_header(booster_user))
    preview = profile.json()["voice_url"]
    assert "review_signature=" in preview and (await _media(client, preview)).status_code == 200
    assert (await _media(client, preview + "&review_expires=1")).status_code == 404
    from app.services import media_access
    now = media_access.time.time()
    with monkeypatch.context() as patch:
        patch.setattr(media_access.time, "time", lambda: now + 301)
        assert (await _media(client, preview)).status_code == 404
    user = await db_session.get(User, user_id)
    user.voice_url = None
    await db_session.commit()
    assert (await _media(client, voice_review_url(key_from_url(url)))).status_code == 404


async def test_voice_urls_never_bypass_visibility_with_cos_or_cdn(client, admin_user, registered_user, booster_user, db_session, monkeypatch):
    user_id, url, _ = await _voice(db_session, booster_user)
    config = storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture", cdn_domain="cdn.invalid")
    monkeypatch.setattr(storage_service, "peek_storage_config", lambda: config)
    response = await _media(client, url)
    assert response.status_code == 200 and "location" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    public = await sign_urls_in_payload(db_session, {"voice_url": url})
    assert public["voice_url"] == url
    user = await db_session.get(User, user_id)
    user.profile_hidden = True
    await db_session.commit()
    viewer = await db_session.get(User, registered_user["user"]["id"])
    assert not await authorize_url(db_session, viewer, url)
    assert await resign_for_user(db_session, viewer, url) is None
    admin = await db_session.get(User, admin_user["user"]["id"])
    assert "review_signature=" in await resign_for_user(db_session, admin, url)


async def test_deletion_clears_only_its_signed_cache_entries(client, admin_user, booster_user, db_session):
    user_id, url, _ = await _voice(db_session, booster_user)
    keys = [key_from_url(url), "products/keep.png"]
    for key in keys:
        db_session.add(SignedUrlCache(object_key=key, expire_at=datetime.now() + timedelta(days=1), url="fixture"))
    await db_session.commit()
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200
    assert list((await db_session.scalars(select(SignedUrlCache.object_key))).all()) == ["products/keep.png"]


async def test_concurrent_new_upload_survives_locked_moderation(client, admin_user, booster_user, db_session, monkeypatch):
    user_id, url, old_path = await _voice(db_session, booster_user)
    entered, release = asyncio.Event(), asyncio.Event()
    original = storage_service.delete_for_config

    async def cloud_config(_db):
        return storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture")

    async def remove(key, config):
        if config.mode == "COS":
            entered.set()
            await release.wait()
        else:
            await original(key, config)

    monkeypatch.setattr(storage_service, "get_cos_config", cloud_config)
    monkeypatch.setattr(storage_service, "delete_for_config", remove)
    deletion = asyncio.create_task(_remove(client, admin_user, user_id, url))
    await asyncio.wait_for(entered.wait(), 10)
    new_url = f"/uploads/voices/{user_id}/new.mp3"
    new_path = old_path.with_name("new.mp3")

    async def replace():
        async with db_module.async_session_factory() as session:
            user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
            user.voice_url, user.voice_duration_ms = new_url, 2000
            new_path.write_bytes(b"new-audio")
            await session.commit()

    replacement = asyncio.create_task(replace())
    try:
        await asyncio.sleep(0.05)
        assert not replacement.done()
    finally:
        release.set()
    result, _ = await asyncio.wait_for(asyncio.gather(deletion, replacement), 10)
    assert result.status_code == 200 and not old_path.exists() and new_path.exists()
    assert (await _media(client, new_url)).status_code == 200
    assert (await _remove(client, admin_user, user_id, url)).status_code == 409
    assert new_path.exists()


async def test_failed_database_commit_can_retry_physically_deleted_voice(client, admin_user, booster_user, db_session, monkeypatch):
    user_id, url, path = await _voice(db_session, booster_user)
    original = AsyncSession.commit
    once = True

    async def commit(session):
        nonlocal once
        audit = session.info.get("admin_audit")
        if once and audit is not None and audit.path.endswith("/voice"):
            once = False
            raise RuntimeError("injected moderation commit failure")
        await original(session)

    monkeypatch.setattr(AsyncSession, "commit", commit)
    with pytest.raises(RuntimeError, match="injected moderation commit failure"):
        await _remove(client, admin_user, user_id, url)
    assert not path.exists()
    user = await db_session.get(User, user_id)
    await db_session.refresh(user)
    assert user.voice_url == url
    assert (await _remove(client, admin_user, user_id, url)).status_code == 200


def test_new_cos_voice_is_private_and_uncached_without_changing_image_policy():
    calls = []

    class Client:
        def put_object(self, **kwargs):
            calls.append(kwargs)

        def upload_file(self, **kwargs):
            calls.append(kwargs)

    storage_service._cos_put(Client(), "fixture", "voices/1/new.mp3", b"fixture", "audio/mpeg")
    storage_service._cos_put(Client(), "fixture", "products/image.png", b"fixture", "image/png")
    assert calls[0]["ACL"] == "private" and calls[0]["CacheControl"] == "no-store"
    assert "ACL" not in calls[1] and "CacheControl" not in calls[1]
    storage_service._cos_upload_file(Client(), "fixture", "voices/1/legacy.wav", "fixture.wav", "audio/wav")
    assert calls[2]["ACL"] == "private" and calls[2]["CacheControl"] == "no-store"
    assert urlsplit(voice_review_url("voices/1/new.mp3")).path == "/uploads/voices/1/new.mp3"
