"""HTTP/MySQL acceptance for private review versions and immutable applications."""
import asyncio
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import settings
from app.core.post_commit import _background_tasks
from app.main import app
from app.models.user import User
from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
from app.services import storage_service, voice_service
from app.services.url_signing import authorize_url, resign_for_user
from tests.conftest import auth_header


@pytest.fixture(autouse=True)
def isolated_media(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    for route in app.routes:
        if getattr(route, "path", None) == "/uploads":
            monkeypatch.setattr(route.app, "directory", str(tmp_path))
            monkeypatch.setattr(route.app, "all_directories", [str(tmp_path)])
    monkeypatch.setattr(voice_service, "normalize_voice", lambda data, suffix: (b"normalized-audio", ".mp3", "audio/mpeg", 1000))
    monkeypatch.setattr(storage_service, "_cos_client", lambda *_: pytest.fail("External storage is forbidden in acceptance tests"))
    storage_service.invalidate_storage_config_cache()
    yield
    storage_service.invalidate_storage_config_cache()


async def upload(client, actor):
    response = await client.post("/boosters/me/voice", headers=auth_header(actor), files={"audio": ("intro.mp3", b"input-audio", "audio/mpeg")})
    assert response.status_code == 200, response.text
    return response.json()


async def review(client, admin, voice, approve=True, reason="试听确认符合要求"):
    return await client.post(f"/admin/moderation/voices/{voice['id']}/review", headers=auth_header(admin),
        json={"version": voice["version"], "approve": approve, "reason": reason})


async def media(client, url):
    return await client.get("http://test" + url)


def path(url):
    return Path(settings.UPLOAD_DIR) / urlsplit(url).path.removeprefix("/uploads/")


async def hooks():
    if _background_tasks:
        await asyncio.gather(*list(_background_tasks))


async def test_first_voice_stays_private_until_version_approved(client, booster_user, admin_user, registered_user, db_session):
    result = await upload(client, booster_user)
    voice = result["submission"]
    assert result["url"] is None and voice["status"] == "PENDING"
    raw = urlsplit(voice["url"]).path
    assert (await media(client, raw)).status_code == 404
    assert (await media(client, voice["url"])).status_code == 200
    other = await db_session.get(User, registered_user["user"]["id"])
    assert not await authorize_url(db_session, other, raw)
    assert await resign_for_user(db_session, other, raw) is None
    queue = (await client.get("/admin/moderation/voices", headers=auth_header(admin_user))).json()
    assert queue["items"][0]["version"] == voice["version"] and queue["total"] == 1
    response = await review(client, admin_user, voice)
    assert response.status_code == 200, response.text
    assert response.json()["reviewed_by_admin_id"] == admin_user["user"]["id"]
    assert response.json()["reviewed_at"] and response.json()["review_note"]
    assert (await media(client, raw)).status_code == 200
    assert (await review(client, admin_user, voice)).status_code == 409


async def test_replacement_rejection_and_delete_preserve_correct_references(client, booster_user, admin_user):
    first = (await upload(client, booster_user))["submission"]
    assert (await review(client, admin_user, first)).status_code == 200
    second = await upload(client, booster_user)
    assert urlsplit(second["url"]).path == urlsplit(first["url"]).path
    assert path(first["url"]).exists() and path(second["submission"]["url"]).exists()
    rejected = await review(client, admin_user, second["submission"], False, "请去除联系方式后重传")
    assert rejected.status_code == 200, rejected.text
    await hooks()
    assert path(first["url"]).exists() and not path(second["submission"]["url"]).exists()
    state = (await client.get("/users/me/voice-review", headers=auth_header(booster_user))).json()
    assert state["submission"]["status"] == "REJECTED" and state["url"]
    pending = (await upload(client, booster_user))["submission"]
    assert (await client.delete("/boosters/me/voice", headers=auth_header(booster_user))).status_code == 200
    await hooks()
    assert not path(first["url"]).exists() and not path(pending["url"]).exists()
    assert (await media(client, pending["url"])).status_code == 404
    assert (await review(client, admin_user, pending)).status_code == 409


async def test_new_pending_version_conflicts_with_stale_review_and_old_signature(client, booster_user, admin_user):
    first = (await upload(client, booster_user))["submission"]
    second = (await upload(client, booster_user))["submission"]
    await hooks()
    assert second["version"] == first["version"] + 1
    assert (await review(client, admin_user, first)).status_code == 409
    assert (await media(client, first["url"])).status_code == 404
    assert not path(first["url"]).exists() and path(second["url"]).exists()
    assert (await review(client, admin_user, second)).status_code == 200
    tampered = second["url"].replace(urlsplit(second["url"]).path, urlsplit(first["url"]).path)
    assert (await media(client, tampered)).status_code == 404


async def test_finance_cannot_preview_pending_voice_or_review_it(client, booster_user, admin_user, db_session):
    voice = (await upload(client, booster_user))["submission"]
    finance = await db_session.get(User, admin_user["user"]["id"])
    finance.admin_role = "FINANCE"
    await db_session.commit()
    raw = urlsplit(voice["url"]).path
    assert not await authorize_url(db_session, finance, raw)
    assert (await review(client, admin_user, voice)).status_code == 403


async def test_expired_pending_capability_and_two_concurrent_reviews(client, booster_user, admin_user):
    voice = (await upload(client, booster_user))["submission"]
    from urllib.parse import parse_qs, urlencode
    parsed = urlsplit(voice["url"])
    fields = parse_qs(parsed.query)
    fields["review_expires"] = ["1"]
    expired = parsed.path + "?" + urlencode({name: value[0] for name, value in fields.items()})
    assert (await media(client, expired)).status_code == 404
    responses = await asyncio.gather(review(client, admin_user, voice, True), review(client, admin_user, voice, False))
    assert sorted(response.status_code for response in responses) == [200, 409]


def image():
    output = BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, format="PNG")
    return output.getvalue()


async def apply(client, actor, hero="李白"):
    response = await client.post("/users/booster-application", headers=auth_header(actor),
        data={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "note": f"{hero}擅长介绍",
              "heroes": f'["{hero}"]', "rank_tags": '["王者"]'},
        files={"proof_image": ("proof.png", image(), "image/png"), "trial_audio": ("trial.mp3", b"input-audio", "audio/mpeg")})
    assert response.status_code == 200, response.text
    return response.json()


async def test_application_revisions_keep_proofs_trial_and_review_history_isolated(client, registered_user, admin_user, booster_user, db_session):
    first = await apply(client, registered_user)
    assert (await media(client, urlsplit(first["proof_url"]).path)).status_code == 404
    assert (await media(client, first["proof_url"])).status_code == 200
    assert (await media(client, urlsplit(first["trial_voice_url"]).path)).status_code == 404
    assert (await media(client, first["trial_voice_url"])).status_code == 200
    rejected_first = await client.post(f"/admin/moderation/applications/{first['id']}/review", headers=auth_header(admin_user),
        json={"version": first["version"], "approve": False, "review_note": "请补充最新证明"})
    assert rejected_first.status_code == 200, rejected_first.text
    second = await apply(client, registered_user, "露娜")
    assert second["version"] == 2 and second["heroes"] == ["露娜"]
    stale = await client.post(f"/admin/moderation/applications/{first['id']}/review", headers=auth_header(admin_user),
        json={"version": first["version"], "approve": True})
    assert stale.status_code == 409
    rejected = await client.post(f"/admin/moderation/applications/{second['id']}/review", headers=auth_header(admin_user),
        json={"version": second["version"], "approve": False, "review_note": "请补充段位证明"})
    assert rejected.status_code == 200, rejected.text
    assert (await media(client, urlsplit(second["trial_voice_url"]).path)).status_code == 404
    third = await apply(client, registered_user, "韩信")
    approved = await client.post(f"/admin/moderation/applications/{third['id']}/review", headers=auth_header(admin_user),
        json={"version": third["version"], "approve": True, "review_note": "资料与试音通过"})
    assert approved.status_code == 200, approved.text
    user = await db_session.get(User, registered_user["user"]["id"])
    from app.models.notification import Notification, NotificationType
    notices = (await db_session.scalars(select(Notification).where(Notification.user_id == user.id,
        Notification.type.in_([NotificationType.APPLICATION_APPROVED, NotificationType.APPLICATION_REJECTED])))).all()
    assert len(notices) == 3
    assert {notice.type for notice in notices} == {NotificationType.APPLICATION_APPROVED, NotificationType.APPLICATION_REJECTED}
    assert all(notice.link == "/apply" for notice in notices)
    assert user.heroes == ["韩信"] and user.voice_url == urlsplit(third["trial_voice_url"]).path
    assert (await media(client, user.voice_url)).status_code == 200
    history = (await client.get("/users/me/booster-application/history", headers=auth_header(registered_user))).json()["items"]
    assert [row["status"] for row in history] == ["APPROVED", "REJECTED", "REJECTED"]
    assert [row["heroes"] for row in history] == [["韩信"], ["露娜"], ["李白"]]
    assert len({urlsplit(row["proof_url"]).path for row in history}) == 3
    assert len({urlsplit(row["trial_voice_url"]).path for row in history}) == 3
    assert history[1]["review_note"] == "请补充段位证明" and history[1]["reviewed_at"]
    other = await db_session.get(User, booster_user["user"]["id"])
    assert not await authorize_url(db_session, other, urlsplit(first["trial_voice_url"]).path)
    assert not await authorize_url(db_session, other, urlsplit(first["proof_url"]).path)
    queue = (await client.get("/admin/moderation/applications", headers=auth_header(admin_user), params={"status": "", "user_id": user.id})).json()
    assert queue["total"] == 3


async def test_application_requires_trial_and_hero_labels(client, registered_user):
    response = await client.post("/users/booster-application", headers=auth_header(registered_user),
        data={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者"},
        files={"proof_image": ("proof.png", image(), "image/png")})
    assert response.status_code == 422


@pytest.mark.parametrize("remover", ["moderator", "owner"])
async def test_removing_approved_application_voice_preserves_private_history_and_revokes_public_preview(
        client, registered_user, admin_user, booster_user, db_session, remover):
    application = await apply(client, registered_user)
    approved = await client.post(f"/admin/moderation/applications/{application['id']}/review", headers=auth_header(admin_user),
        json={"version": application["version"], "approve": True, "review_note": "申请证明与试音通过"})
    assert approved.status_code == 200, approved.text
    owner_id = registered_user["user"]["id"]
    raw = urlsplit(application["trial_voice_url"]).path
    public_listing = (await client.get("/admin/moderation/boosters", headers=auth_header(admin_user))).json()["items"]
    old_public_preview = next(item["voice_url"] for item in public_listing if item["id"] == owner_id)
    owner_profile = (await client.get(f"/boosters/{owner_id}", headers=auth_header(registered_user))).json()
    old_owner_preview = owner_profile["voice_url"]
    assert (await media(client, old_public_preview)).status_code == 200
    assert (await media(client, raw)).status_code == 200
    if remover == "moderator":
        removed = await client.request("DELETE", f"/admin/moderation/boosters/{owner_id}/voice", headers=auth_header(admin_user),
            json={"expected_voice_url": old_public_preview, "reason": "移除公开展示，保留审核记录"})
        assert removed.status_code == 200, removed.text
        assert removed.json()["application_trial_retained"] is True
        assert "申请试音保留" in removed.json()["message"]
    else:
        removed = await client.delete("/boosters/me/voice", headers=auth_header(registered_user))
        assert removed.status_code == 200, removed.text
    await hooks()
    user = await db_session.get(User, owner_id)
    assert user.voice_url is None and user.voice_duration_ms is None
    assert path(raw).exists()
    assert (await media(client, raw)).status_code == 404
    assert (await media(client, old_public_preview)).status_code == 404
    assert (await media(client, old_owner_preview)).status_code == 404
    public_profile = (await client.get(f"/boosters/{owner_id}")).json()
    assert public_profile["voice_url"] is None
    directory = (await client.get("/boosters", params={"q": str(owner_id), "has_voice": "true"})).json()
    assert not any(item["id"] == owner_id for item in directory["items"])
    history = (await client.get("/users/me/booster-application/history", headers=auth_header(registered_user))).json()["items"][0]
    assert history["status"] == "APPROVED" and history["review_note"] == "申请证明与试音通过"
    assert history["reviewed_by_admin_id"] == admin_user["user"]["id"] and history["reviewed_at"]
    assert history["trial_voice_url"] and (await media(client, history["trial_voice_url"])).status_code == 200
    assert history["trial_voice_url"] != old_public_preview
    operator_history = (await client.get("/admin/moderation/applications", headers=auth_header(admin_user),
        params={"status": "", "user_id": owner_id})).json()["items"][0]
    assert (await media(client, operator_history["trial_voice_url"])).status_code == 200
    voice = await db_session.scalar(select(VoiceSubmission).where(VoiceSubmission.url == raw))
    assert voice.status == "APPROVED" and voice.review_note == "申请证明与试音通过"
    other = await db_session.get(User, booster_user["user"]["id"])
    assert not await authorize_url(db_session, other, raw)
    assert await resign_for_user(db_session, other, raw) is None
    owner_resigned = await resign_for_user(db_session, user, raw)
    assert owner_resigned and (await media(client, owner_resigned)).status_code == 200


async def test_voice_failure_compensation_preserves_current_approved_and_pending(client, booster_user, admin_user, monkeypatch):
    approved = (await upload(client, booster_user))["submission"]
    assert (await review(client, admin_user, approved)).status_code == 200
    pending = (await upload(client, booster_user))["submission"]
    original = storage_service.save_bytes_for_config
    failed = []
    async def fail_save(data, key, content_type, config):
        await original(data, key, content_type, config)
        failed.append(key)
        raise storage_service.StorageError("injected failure after object write")
    monkeypatch.setattr(storage_service, "save_bytes_for_config", fail_save)
    response = await client.post("/boosters/me/voice", headers=auth_header(booster_user), files={"audio": ("intro.mp3", b"input", "audio/mpeg")})
    assert response.status_code == 503, response.text
    await hooks()
    assert path(approved["url"]).exists() and path(pending["url"]).exists()
    assert failed and not (Path(settings.UPLOAD_DIR) / failed[0]).exists()
    assert (await review(client, admin_user, pending)).status_code == 200
