"""Private audio requires the current viewer as well as a valid resource URL."""
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import verify_token
from app.models.user import User
from app.models.user_session import UserSession
from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
from app.services import storage_service
from app.services.media_access import voice_review_url
from tests.conftest import auth_header


@pytest.fixture(autouse=True)
def voice_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    config = storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture")
    monkeypatch.setattr(storage_service, "peek_storage_config", lambda: config)

    async def read(key, _config):
        return await storage_service.read_local_bytes(key)

    monkeypatch.setattr(storage_service, "read_bytes_for_config", read)
    yield
    storage_service.invalidate_storage_config_cache()


async def private_voice(db, owner, *, history=False):
    user_id = owner["user"]["id"]
    key = f"voices/{user_id}/private.mp3"
    voice = VoiceSubmission(user_id=user_id, version=1, purpose="APPLICATION" if history else "PROFILE",
                            status="REJECTED" if history else "PENDING", url=f"/uploads/{key}", duration_ms=1000)
    db.add(voice)
    await db.flush()
    if history:
        db.add(BoosterApplicationHistory(user_id=user_id, version=1, snapshot={},
                                       voice_submission_id=voice.id, status="REJECTED"))
    await db.commit()
    output = Path(settings.UPLOAD_DIR) / key
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"private-audio")
    return voice_review_url(key, history=history)


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("viewer", ["other", "anonymous", "invalid"])
async def test_signed_pending_voice_cannot_be_replayed_by_other_viewers(
        raw_client, booster_user, registered_user, db_session, method, viewer):
    url = await private_voice(db_session, booster_user)
    headers = auth_header(registered_user) if viewer == "other" else (
        {"Authorization": "Bearer invalid-token"} if viewer == "invalid" else {})
    raw_client.cookies.clear()
    response = await raw_client.request(method, "http://test" + url, headers=headers)
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert response.content != b"private-audio"


@pytest.mark.parametrize("history", [False, True])
async def test_owner_and_current_operator_can_play_private_voice(
        raw_client, booster_user, admin_user, db_session, history):
    url = await private_voice(db_session, booster_user, history=history)
    for actor in (booster_user, admin_user):
        response = await raw_client.get("http://test" + url, headers=auth_header(actor))
        assert response.status_code == 200 and response.content == b"private-audio"
    assert (await raw_client.get("http://test" + urlsplit(url).path,
                                 headers=auth_header(booster_user))).status_code == 404


@pytest.mark.parametrize("history", [False, True])
async def test_private_voice_rejects_finance_and_other_account_with_owner_browser_cookie(
        raw_client, booster_user, registered_user, admin_user, db_session, history):
    url = await private_voice(db_session, booster_user, history=history)
    owner_profile = await raw_client.get("/auth/me", headers=auth_header(booster_user))
    assert owner_profile.status_code == 200
    assert (await raw_client.get("http://test" + url)).status_code == 200
    # Explicit bearer identity takes precedence over a previous browser account.
    assert (await raw_client.get("http://test" + url, headers=auth_header(registered_user))).status_code == 404
    finance = await db_session.get(User, admin_user["user"]["id"])
    finance.admin_role = "FINANCE"
    await db_session.commit()
    assert (await raw_client.get("http://test" + url, headers=auth_header(admin_user))).status_code == 404


@pytest.mark.parametrize("invalidated", ["revoked", "expired", "password", "inactive"])
async def test_private_voice_revalidates_browser_device_session(
        raw_client, booster_user, db_session, invalidated):
    url = await private_voice(db_session, booster_user)
    profile = await raw_client.get("/auth/me", headers=auth_header(booster_user))
    assert profile.status_code == 200
    assert (await raw_client.get("http://test" + url)).status_code == 200
    payload = verify_token(booster_user["access_token"], token_type="access")
    user = await db_session.get(User, booster_user["user"]["id"])
    session = await db_session.scalar(select(UserSession).where(UserSession.sid == payload["sid"]))
    if invalidated == "revoked":
        session.revoked_at = datetime.now()
    elif invalidated == "expired":
        session.expires_at = datetime.now() - timedelta(days=1)
    elif invalidated == "password":
        user.token_version += 1
    else:
        user.is_active = False
    await db_session.commit()
    assert (await raw_client.get("http://test" + url)).status_code == 404


async def test_browser_voice_cookie_is_http_only_scoped_and_not_api_auth(
        raw_client, booster_user, db_session):
    url = await private_voice(db_session, booster_user)
    response = await raw_client.get("/auth/me", headers=auth_header(booster_user))
    cookie = response.headers.get("set-cookie", "")
    assert "HttpOnly" in cookie and "Path=/uploads/voices/" in cookie
    assert "SameSite=lax" in cookie
    assert (await raw_client.get("http://test" + url)).status_code == 200
    assert (await raw_client.get("/auth/me")).status_code == 401


@pytest.mark.parametrize("token_endpoint", ["login", "refresh", "password"])
async def test_login_and_token_refresh_restore_native_private_audio_without_a_bearer_request(
        raw_client, booster_user, db_session, token_endpoint):
    url = await private_voice(db_session, booster_user)
    raw_client.cookies.clear()
    if token_endpoint == "login":
        body = {"email": "booster@example.com", "password": "BoostPass123"}
    elif token_endpoint == "refresh":
        body = {"refresh_token": booster_user["refresh_token"]}
    else:
        body = {"current_password": "BoostPass123", "new_password": "NextBoostPass123"}
    route = "change-password" if token_endpoint == "password" else token_endpoint
    response = await raw_client.post(f"/auth/{route}", json=body,
                                    headers=auth_header(booster_user) if token_endpoint == "password" else {})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers.get("set-cookie", "")
    assert (await raw_client.get("http://test" + url)).status_code == 200


async def test_switching_browser_account_replaces_owner_private_voice_access(
        raw_client, booster_user, registered_user, db_session):
    url = await private_voice(db_session, booster_user)
    assert (await raw_client.get("/auth/me", headers=auth_header(booster_user))).status_code == 200
    assert (await raw_client.get("http://test" + url)).status_code == 200
    assert (await raw_client.get("/auth/me", headers=auth_header(registered_user))).status_code == 200
    assert (await raw_client.get("http://test" + url)).status_code == 404


@pytest.mark.parametrize("debug,scheme,hostname,forwarded,secure", [
    (False, "https", "test", None, True),
    (True, "https", "test", None, True),
    (False, "http", "test", None, False),
    (False, "http", "127.0.0.1", None, False),
    (False, "http", "192.168.1.10", None, True),
    (True, "http", "192.168.1.10", None, False),
    (True, "http", "test", "https", True),
])
async def test_voice_cookie_secure_matches_https_and_explicit_http_preview_policy(
        raw_client, booster_user, monkeypatch, debug, scheme, hostname, forwarded, secure):
    monkeypatch.setattr(settings, "DEBUG", debug)
    headers = auth_header(booster_user)
    if forwarded:
        headers["X-Forwarded-Proto"] = forwarded
    response = await raw_client.get(f"{scheme}://{hostname}/api/v1/auth/me", headers=headers)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert ("; Secure" in cookie) is secure
    assert "HttpOnly" in cookie and "Path=/uploads/voices/" in cookie


async def test_unrelated_api_response_does_not_rewrite_voice_cookie(raw_client, booster_user):
    response = await raw_client.get("/notifications/settings", headers=auth_header(booster_user))
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
