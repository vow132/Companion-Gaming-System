"""Public discovery, application abuse and credit administration regressions."""

import asyncio
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import event, func, select

from app.core.config import settings
from app.models.admin_audit import AdminAuditLog
from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.order import Order
from app.models.user import User
from app.models.voice_submission import BoosterApplicationHistory
from app.services import storage_service, url_signing, voice_service
from tests.conftest import _engine, auth_header


@pytest.fixture
def cos_signing(monkeypatch):
    config = SimpleNamespace(mode="COS", bucket="test-bucket", region="test-region", secret_id="test-id",
                             secret_key="test-key", cdn_domain=None)

    async def load_config(db):
        return config

    async def exists(key, config):
        return True

    monkeypatch.setattr(url_signing, "_load_config", load_config)
    monkeypatch.setattr(storage_service, "exists_for_config", exists)
    monkeypatch.setattr(url_signing, "_build_client", lambda _: SimpleNamespace(
        get_presigned_url=lambda **kwargs: f"https://media.test/{kwargs['Key']}?q-signature=test"))
    monkeypatch.setattr(url_signing, "_EXISTS_CACHE", {})


@pytest.fixture
async def service_cards(db_session, booster_user):
    owner = await db_session.get(User, booster_user["user"]["id"])
    owner.avatar_url = f"/uploads/avatars/{owner.id}/avatar.png"
    game = Game(name="审核服务搜索", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    cards = [BoosterService(booster_id=owner.id, game_id=game.id, title=f"搜索服务{hidden}", service_type="陪玩",
        price_per_hour=10, cover_url="/uploads/products/cover.png", moderation_hidden=hidden)
        for hidden in (False, True)]
    db_session.add_all(cards)
    await db_session.commit()
    return cards


@pytest.mark.parametrize("surface", ["search", "user"])
async def test_discovery_hides_moderated_services_and_signs_media(client, booster_user, service_cards, cos_signing, surface):
    response = await client.get("/search/", params={"type": "services", "q": "搜索服务"}) if surface == "search" else (
        await client.get(f"/users/{booster_user['user']['id']}/services"))
    assert response.status_code == 200, response.text
    items = response.json()["services"]["items"] if surface == "search" else response.json()
    assert [item["id"] for item in items] == [service_cards[0].id]
    assert items[0]["cover_url"].startswith("https://media.test/")


async def test_public_profiles_only_expose_boosters_and_sign_avatars(client, registered_user, booster_user, admin_user,
                                                                   service_cards, cos_signing):
    for actor in (registered_user, admin_user):
        assert (await client.get(f"/users/{actor['user']['id']}/profile")).status_code == 404
    profile = await client.get(f"/users/{booster_user['user']['id']}/profile")
    assert profile.status_code == 200, profile.text
    assert profile.json()["avatar_url"].startswith("https://media.test/")
    owner = await client.get(f"/users/{registered_user['user']['id']}/profile", headers=auth_header(registered_user))
    assert owner.status_code == 200
    administrator = await client.get(f"/users/{registered_user['user']['id']}/profile", headers=auth_header(admin_user))
    assert administrator.status_code == 200


async def test_order_search_signs_private_attachments(client, registered_user, admin_user, service_cards, cos_signing, db_session):
    order = Order(user_id=registered_user["user"]["id"], game_id=service_cards[0].game_id, game_name="审核服务搜索",
                  current_rank="钻石", target_rank="王者", price=10, description_raw="图片搜索",
                  attachments=["/uploads/orders/search.png"])
    db_session.add(order)
    await db_session.commit()
    response = await client.get("/search/", params={"type": "orders", "q": "图片搜索"}, headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert response.json()["orders"]["items"][0]["attachments"][0]["url"].startswith("https://media.test/")


@pytest.mark.parametrize("path,limit", [("/search/?type=services", 30), ("/users/999/profile", 60)])
async def test_anonymous_discovery_is_ip_limited(client, rate_limits_enabled, path, limit):
    for _ in range(limit):
        response = await client.get(path)
        assert response.status_code in (200, 404), response.text
    blocked = await client.get(path)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def proof_image():
    output = BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, format="PNG")
    return output.getvalue()


async def application(client, actor, **data):
    return await client.post("/users/booster-application", headers=auth_header(actor),
        data={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "heroes": '["李白"]', **data},
        files={"proof_image": ("proof.png", proof_image(), "image/png"),
               "trial_audio": ("trial.mp3", b"input-audio", "audio/mpeg")})


@pytest.fixture
def application_media(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(voice_service, "normalize_voice", lambda *_: (b"audio", ".mp3", "audio/mpeg", 1000))
    storage_service.invalidate_storage_config_cache()
    yield
    storage_service.invalidate_storage_config_cache()


async def test_pending_application_rejects_resubmission_before_processing(client, registered_user, db_session,
                                                                        application_media, monkeypatch):
    first = await application(client, registered_user)
    assert first.status_code == 200, first.text
    monkeypatch.setattr(voice_service, "normalize_voice", lambda *_: pytest.fail("Pending applications must not transcode"))
    second = await application(client, registered_user)
    assert second.status_code == 409, second.text
    assert await db_session.scalar(select(func.count(BoosterApplicationHistory.id))) == 1


async def test_application_processing_finishes_before_user_lock(client, registered_user, application_media, monkeypatch):
    locked = False
    processed = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        nonlocal locked
        if "FROM users" in statement and "FOR UPDATE" in statement.upper():
            locked = True

    def transcode(*_):
        assert not locked, "ffmpeg must run before the user row lock"
        processed.append("voice")
        return b"audio", ".mp3", "audio/mpeg", 1000

    async def upload(*_):
        assert not locked, "Storage uploads must finish before the user row lock"
        processed.append("upload")

    monkeypatch.setattr(voice_service, "normalize_voice", transcode)
    monkeypatch.setattr(storage_service, "save_bytes_for_config", upload)
    event.listen(_engine.sync_engine, "before_cursor_execute", observe)
    try:
        result = await application(client, registered_user)
        assert result.status_code == 200, result.text
    finally:
        event.remove(_engine.sync_engine, "before_cursor_execute", observe)
    assert locked and processed.count("upload") == 2 and processed.count("voice") == 1


async def test_concurrent_applications_create_one_history_and_clean_losing_uploads(client, registered_user, db_session,
                                                                                 application_media, monkeypatch):
    uploaded = 0
    both_uploaded = asyncio.Event()
    stage = voice_service.stage_voice_asset

    async def concurrent_stage(*args):
        nonlocal uploaded
        url = await stage(*args)
        uploaded += 1
        if uploaded == 2:
            both_uploaded.set()
        await asyncio.wait_for(both_uploaded.wait(), timeout=10)
        return url

    monkeypatch.setattr(voice_service, "stage_voice_asset", concurrent_stage)
    responses = await asyncio.gather(application(client, registered_user), application(client, registered_user))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert await db_session.scalar(select(func.count(BoosterApplicationHistory.id))) == 1
    directory = Path(settings.UPLOAD_DIR)
    assert len(list(directory.glob("booster-proof-*"))) == 1
    assert len(list(directory.glob("voices/*/*.mp3"))) == 1


async def test_application_rate_limit_covers_invalid_attempts(client, registered_user, rate_limits_enabled):
    for _ in range(3):
        response = await application(client, registered_user, heroes="bad-json")
        assert response.status_code == 400, response.text
    blocked = await application(client, registered_user, heroes="bad-json")
    assert blocked.status_code == 429, blocked.text


@pytest.mark.parametrize("role,expected", [("FINANCE", 403), ("OPERATOR", 200), ("SUPER_ADMIN", 200)])
async def test_recalculate_credit_obeys_admin_job_and_records_audit(client, admin_user, booster_user, db_session, role, expected):
    administrator = await db_session.get(User, admin_user["user"]["id"])
    administrator.admin_role = role
    booster = await db_session.get(User, booster_user["user"]["id"])
    booster.credit_score = 1
    await db_session.commit()
    path = f"/users/{booster.id}/recalculate-credit"
    response = await client.post(path, headers=auth_header(admin_user))
    assert response.status_code == expected, response.text
    if expected == 200:
        audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.path == "/api/v1" + path))
        assert audit is not None and audit.target_ids == {"user_id": booster.id}
        assert any("credit_score" in change["fields"] for change in audit.changes)
    else:
        await db_session.refresh(booster)
        assert booster.credit_score == 1
