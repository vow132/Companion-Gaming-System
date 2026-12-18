"""Real MySQL transactions and local files for voice resource lifecycles."""
import asyncio
import threading
import wave
from contextlib import asynccontextmanager, suppress
from io import BytesIO
from pathlib import Path

import anyio
import httpx
import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from app.core.config import settings
from app.core.post_commit import _background_tasks
from app.core.security import encrypt_text
from app.db import session as db_module
from app.middleware_uploads import UploadsStorageMiddleware
from app.models.site_setting import SiteSetting
from app.models.user import User, UserRole
from app.models.voice_submission import VoiceSubmission
from app.services.voice_moderation_service import review_voice
from app.services import storage_service, voice_service
from tests.conftest import _test_url


def _wav():
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * 16000)
    return output.getvalue()


def _audio():
    return UploadFile(BytesIO(_wav()), filename="intro.wav")


def _path(url):
    return Path(settings.UPLOAD_DIR) / url.removeprefix("/uploads/")


async def _wait_hooks():
    if _background_tasks:
        await asyncio.gather(*list(_background_tasks))


@asynccontextmanager
async def _request():
    """Run the production dependency rather than duplicating its commit logic."""
    dependency = db_module.get_async_session()
    db = await anext(dependency)
    try:
        try:
            yield db
        except BaseException as exc:
            await dependency.athrow(exc)
            raise
        else:
            with suppress(StopAsyncIteration):
                await anext(dependency)
    finally:
        await dependency.aclose()


class ControlledSession(AsyncSession):
    async def commit(self):
        failure = self.info.pop("commit_failure", None)
        if failure == "before":
            raise RuntimeError("injected commit failure")
        await super().commit()
        if failure == "after":
            raise RuntimeError("injected lost commit acknowledgement")


@pytest.fixture(autouse=True)
def isolated_voice_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    storage_service.invalidate_storage_config_cache()

    def unexpected_cos(*_args, **_kwargs):
        raise AssertionError("Voice resource tests require a COS test double")

    monkeypatch.setattr(storage_service, "_cos_client", unexpected_cos)
    yield
    storage_service.invalidate_storage_config_cache()


@pytest.fixture
async def resource_pool(monkeypatch):
    engine = create_async_engine(
        _test_url, poolclass=AsyncAdaptedQueuePool, pool_size=2, max_overflow=0,
        pool_timeout=3, isolation_level="READ COMMITTED",
        connect_args={"init_command": "SET time_zone = '+00:00'"},
    )
    factory = async_sessionmaker(engine, class_=ControlledSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(db_module, "async_session_factory", factory)
    try:
        yield engine, factory
        await _wait_hooks()
        assert engine.pool.checkedout() == 0
    finally:
        await engine.dispose()


@pytest.fixture
async def voice_user(resource_pool):
    _, factory = resource_pool
    async with factory() as db:
        user = User(email="voice-resource@example.com", username="VoiceResource", hashed_password="unused", role=UserRole.BOOSTER)
        db.add(user)
        db.add(User(email="voice-moderator@example.com", username="VoiceModerator", hashed_password="unused", role=UserRole.ADMIN))
        await db.commit()
        return user.id


async def _stored_url(factory, user_id):
    async with factory() as db:
        return await db.scalar(select(User.voice_url).where(User.id == user_id))


async def _upload(user_id):
    async with _request() as db:
        user = await db.get(User, user_id)
        response = await voice_service.upload_voice(db, user, _audio())
        submission = response["submission"]
        moderator = await db.scalar(select(User).where(User.role == UserRole.ADMIN).limit(1))
        await review_voice(db, moderator, submission["id"], submission["version"], True, "存储生命周期测试已试听通过")
    await _wait_hooks()
    return submission["url"]


async def test_cold_cache_delete_closes_background_session(resource_pool, voice_user):
    engine, factory = resource_pool
    url = await _upload(voice_user)
    assert _path(url).is_file()
    storage_service.invalidate_storage_config_cache()
    async with _request() as db:
        await voice_service.delete_voice(db, await db.get(User, voice_user))
    await _wait_hooks()
    assert await _stored_url(factory, voice_user) is None
    assert not _path(url).exists()
    assert engine.pool.checkedout() == 0


async def test_concurrent_replacement_keeps_only_current_object(resource_pool, voice_user):
    _, factory = resource_pool
    first = await _upload(voice_user)
    responses = await asyncio.gather(_upload(voice_user), _upload(voice_user))
    current = await _stored_url(factory, voice_user)
    assert current in responses
    assert _path(current).is_file()
    assert not _path(first).exists()
    assert all(not _path(url).exists() for url in responses if url != current)


async def test_cos_delete_also_removes_local_fallback(resource_pool, voice_user, monkeypatch):
    url = await _upload(voice_user)
    key = url.removeprefix("/uploads/")
    cloud = storage_service.StorageConfig(mode="COS", secret_id="test", secret_key="test", bucket="test", region="test")
    deleted = []

    async def cloud_config(_db):
        return cloud

    async def remove_cloud(asset_key, config):
        assert config is cloud
        deleted.append(asset_key)

    async def missing_cloud(_key, _config):
        return None

    monkeypatch.setattr(storage_service, "get_storage_config", cloud_config)
    monkeypatch.setattr(storage_service, "peek_storage_config", lambda: cloud)
    monkeypatch.setattr(storage_service, "delete_for_config", remove_cloud)
    monkeypatch.setattr(storage_service, "read_bytes_for_config", missing_cloud)
    app = UploadsStorageMiddleware(Starlette(routes=[Mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR))]))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(url)).status_code == 200
        async with _request() as db:
            await voice_service.delete_voice(db, await db.get(User, voice_user))
        await _wait_hooks()
        assert deleted == [key]
        assert (await client.get(url)).status_code == 404


async def test_cos_failure_still_removes_local_copy(resource_pool, voice_user, monkeypatch):
    url = f"/uploads/voices/{voice_user}/stale.wav"
    _path(url).parent.mkdir(parents=True)
    _path(url).write_bytes(_wav())
    cloud = storage_service.StorageConfig(mode="COS")

    async def fail_delete(_key, _config):
        raise storage_service.StorageError("injected COS failure")

    monkeypatch.setattr(storage_service, "delete_for_config", fail_delete)
    with pytest.raises(storage_service.StorageError, match="injected COS"):
        await voice_service.remove_old_voice(url, voice_user, cloud)
    assert not _path(url).exists()


async def test_local_mode_also_removes_configured_cloud_copy(resource_pool, voice_user, monkeypatch):
    _, factory = resource_pool
    url = await _upload(voice_user)
    async with factory() as db:
        setting = await db.get(SiteSetting, 1)
        setting.storage_mode = "LOCAL"
        setting.cos_secret_id = encrypt_text("test-id")
        setting.cos_secret_key = encrypt_text("test-secret")
        setting.cos_bucket = "previous-cloud"
        setting.cos_region = "test-region"
        await db.commit()
    storage_service.invalidate_storage_config_cache()
    deleted = []

    async def delete(key, config):
        deleted.append((key, config.mode, config.bucket))

    monkeypatch.setattr(storage_service, "delete_for_config", delete)
    async with _request() as db:
        await voice_service.delete_voice(db, await db.get(User, voice_user))
    await _wait_hooks()
    assert deleted == [(url.removeprefix("/uploads/"), "COS", "previous-cloud")]
    assert not _path(url).exists()


async def test_cleanup_skips_current_reference_and_other_owner(resource_pool, voice_user):
    url = await _upload(voice_user)
    await voice_service.remove_old_voice(url, voice_user)
    await voice_service.remove_old_voice(url, voice_user + 1)
    assert _path(url).is_file()


@pytest.mark.parametrize("failure", ["flush", "commit", "storage"])
async def test_failed_upload_removes_new_asset_and_preserves_old(resource_pool, voice_user, monkeypatch, failure):
    _, factory = resource_pool
    old = await _upload(voice_user)
    saved = []
    original_save = storage_service.save_bytes_for_config

    async def save_then_maybe_fail(data, key, content_type, config):
        await original_save(data, key, content_type, config)
        saved.append("/uploads/" + key)
        if failure == "storage":
            raise RuntimeError("injected storage failure")

    monkeypatch.setattr(storage_service, "save_bytes_for_config", save_then_maybe_fail)
    with pytest.raises(RuntimeError, match="injected"):
        async with _request() as db:
            if failure == "flush":
                async def fail_flush(*_args, **_kwargs):
                    raise RuntimeError("injected flush failure")
                monkeypatch.setattr(db, "flush", fail_flush)
            if failure == "commit":
                db.info["commit_failure"] = "before"
            await voice_service.upload_voice(db, await db.get(User, voice_user), _audio())
    assert len(saved) == 1 and not _path(saved[0]).exists()
    assert _path(old).is_file()
    assert await _stored_url(factory, voice_user) == old


async def test_rollback_uses_original_storage_destination(resource_pool, voice_user, monkeypatch):
    original = storage_service.StorageConfig(mode="COS", bucket="original")
    changed = storage_service.StorageConfig(mode="COS", bucket="changed")
    active = original
    saved = []
    deleted = []

    async def get_config(_db):
        return active

    async def save(_data, key, _content_type, config):
        nonlocal active
        saved.append((key, config))
        active = changed

    async def delete(key, config):
        deleted.append((key, config))

    monkeypatch.setattr(storage_service, "get_storage_config", get_config)
    monkeypatch.setattr(storage_service, "save_bytes_for_config", save)
    monkeypatch.setattr(storage_service, "delete_for_config", delete)
    with pytest.raises(RuntimeError, match="injected commit"):
        async with _request() as db:
            db.info["commit_failure"] = "before"
            await voice_service.upload_voice(db, await db.get(User, voice_user), _audio())
    assert deleted == saved and deleted[0][1] is original


@pytest.mark.parametrize("failure", ["acknowledgement", "hook"])
async def test_committed_asset_survives_later_failure(resource_pool, voice_user, monkeypatch, failure):
    _, factory = resource_pool

    async def fail_hooks():
        raise RuntimeError("injected hook failure")

    if failure == "hook":
        monkeypatch.setattr(db_module, "drain_registry", fail_hooks)
    with pytest.raises(RuntimeError, match="injected"):
        async with _request() as db:
            if failure == "acknowledgement":
                db.info["commit_failure"] = "after"
            response = await voice_service.upload_voice(db, await db.get(User, voice_user), _audio())
    assert _path(response["submission"]["url"]).is_file()
    assert await _stored_url(factory, voice_user) is None
    async with factory() as db:
        assert await db.scalar(select(VoiceSubmission.status).where(VoiceSubmission.id == response["submission"]["id"])) == "PENDING"


async def test_cancelled_upload_waits_for_storage_before_cleanup(resource_pool, voice_user, monkeypatch):
    started = threading.Event()
    finish = threading.Event()
    saved = []

    def slow_write(key, data):
        started.set()
        assert finish.wait(5)
        storage_service._local_write(key, data)

    async def slow_save(data, key, _content_type, _config):
        saved.append("/uploads/" + key)
        await anyio.to_thread.run_sync(slow_write, key, data)

    monkeypatch.setattr(storage_service, "save_bytes_for_config", slow_save)
    request = asyncio.create_task(_upload(voice_user))
    try:
        assert await anyio.to_thread.run_sync(started.wait, 5)
        request.cancel()
        await asyncio.sleep(0)
        assert not request.done()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await request
    finally:
        finish.set()
        if not request.done():
            await asyncio.gather(request, return_exceptions=True)
    assert saved and not _path(saved[0]).exists()


async def test_second_cancellation_cannot_interrupt_rollback(resource_pool, voice_user, monkeypatch):
    ready = asyncio.Event()
    rollback_started = asyncio.Event()
    finish_rollback = asyncio.Event()
    never = asyncio.Event()
    saved = []
    original_rollback = ControlledSession.rollback

    async def slow_rollback(db):
        if db.info.pop("slow_rollback", False):
            rollback_started.set()
            await finish_rollback.wait()
        await original_rollback(db)

    async def pending_request():
        async with _request() as db:
            db.info["slow_rollback"] = True
            response = await voice_service.upload_voice(db, await db.get(User, voice_user), _audio())
            saved.append(response["submission"]["url"])
            ready.set()
            await never.wait()

    monkeypatch.setattr(ControlledSession, "rollback", slow_rollback)
    request = asyncio.create_task(pending_request())
    try:
        await asyncio.wait_for(ready.wait(), 5)
        request.cancel()
        await asyncio.wait_for(rollback_started.wait(), 5)
        request.cancel()
        await asyncio.sleep(0)
        assert not request.done()
        finish_rollback.set()
        with pytest.raises(asyncio.CancelledError):
            await request
    finally:
        finish_rollback.set()
        if not request.done():
            await asyncio.gather(request, return_exceptions=True)
    assert saved and not _path(saved[0]).exists()


async def test_decoder_unavailable_returns_503_without_asset(resource_pool, voice_user, monkeypatch):
    def unavailable(_data, _suffix):
        raise voice_service.VoiceDecoderUnavailable("decoder unavailable")

    monkeypatch.setattr(voice_service, "normalize_voice", unavailable)
    with pytest.raises(HTTPException) as error:
        async with _request() as db:
            await voice_service.upload_voice(db, await db.get(User, voice_user), _audio())
    assert error.value.status_code == 503
    assert not any(path.is_file() for path in Path(settings.UPLOAD_DIR).rglob("*"))


async def test_upload_limiter_bounds_file_reads_and_decoding(monkeypatch):
    finish = threading.Event()
    two_started = threading.Event()
    mutex = threading.Lock()
    reads = []
    active = 0
    peak = 0

    class CountedAudio(UploadFile):
        async def read(self, size=-1):
            reads.append(self)
            return await super().read(size)

    def bounded_decoder(_data, _suffix):
        nonlocal active, peak
        with mutex:
            active += 1
            peak = max(peak, active)
            if active == 2:
                two_started.set()
        try:
            assert finish.wait(5)
        finally:
            with mutex:
                active -= 1
        raise ValueError("injected invalid audio")

    monkeypatch.setattr(voice_service, "normalize_voice", bounded_decoder)
    requests = [asyncio.create_task(voice_service.upload_voice(None, None, CountedAudio(BytesIO(_wav()), filename="intro.wav"))) for _ in range(3)]
    try:
        assert await anyio.to_thread.run_sync(two_started.wait, 5)
        assert len(reads) == 2
        finish.set()
        results = await asyncio.gather(*requests, return_exceptions=True)
        assert all(isinstance(result, HTTPException) and result.status_code == 400 for result in results)
    finally:
        finish.set()
        await asyncio.gather(*requests, return_exceptions=True)
    assert len(reads) == 3 and peak == 2
