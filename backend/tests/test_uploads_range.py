"""Exercise the COS proxy's native audio HTTP contract without a real bucket."""

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.responses import Response

from app.middleware_uploads import UploadsStorageMiddleware
from app.services import storage_service


@pytest.fixture
def audio_proxy(monkeypatch):
    config = storage_service.StorageConfig(mode="COS", bucket="fixture", region="fixture", cdn_domain="cdn.example.com")

    async def resolve(_self):
        return config

    async def visible(_self, _key, _scope):
        return True

    async def read(_key, _config):
        return b"0123456789", "audio/mpeg"

    async def fallback(scope, receive, send):
        await Response(status_code=404)(scope, receive, send)

    monkeypatch.setattr(UploadsStorageMiddleware, "_resolve_config", resolve)
    monkeypatch.setattr(UploadsStorageMiddleware, "_voice_is_visible", visible)
    monkeypatch.setattr(storage_service, "read_bytes_for_config", read)
    return UploadsStorageMiddleware(fallback)


@pytest.mark.parametrize("range_header,body,content_range", [
    ("bytes=0-1", b"01", "bytes 0-1/10"),
    ("bytes=3-6", b"3456", "bytes 3-6/10"),
    ("bytes=7-", b"789", "bytes 7-9/10"),
    ("bytes=-3", b"789", "bytes 7-9/10"),
    ("bytes=7-99", b"789", "bytes 7-9/10"),
    ("bytes=-99", b"0123456789", "bytes 0-9/10"),
])
async def test_cos_audio_single_range(audio_proxy, range_header, body, content_range):
    async with AsyncClient(transport=ASGITransport(app=audio_proxy), base_url="http://test") as client:
        response = await client.get("/uploads/voices/1/current.mp3", headers={"Range": range_header})
    assert response.status_code == 206
    assert response.content == body
    assert response.headers["content-range"] == content_range
    assert response.headers["content-length"] == str(len(body))
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("range_header", [
    "bytes=10-", "bytes=20-30", "bytes=8-2", "bytes=-0", "bytes=", "bytes=abc-def",
    "bytes=0-1,4-5", "bytes=" + "9" * 100 + "-",
])
async def test_cos_audio_unsatisfiable_range(audio_proxy, range_header):
    async with AsyncClient(transport=ASGITransport(app=audio_proxy), base_url="http://test") as client:
        response = await client.get("/uploads/voices/1/current.mp3", headers={"Range": range_header})
    assert response.status_code == 416
    assert response.content == b""
    assert response.headers["content-range"] == "bytes */10"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("method,headers", [
    ("GET", {}), ("HEAD", {}), ("HEAD", {"Range": "bytes=0-1"}),
    ("GET", {"Range": "items=0-1"}), ("GET", {"Range": "bytes=0-1", "If-Range": '"old-version"'}),
])
async def test_cos_audio_full_response_and_head(audio_proxy, method, headers):
    async with AsyncClient(transport=ASGITransport(app=audio_proxy), base_url="http://test") as client:
        response = await client.request(method, "/uploads/voices/1/current.mp3", headers=headers)
    assert response.status_code == 200
    assert response.content == (b"" if method == "HEAD" else b"0123456789")
    assert response.headers["content-length"] == "10"
    assert response.headers["accept-ranges"] == "bytes"
    assert "content-range" not in response.headers
    assert response.headers["cache-control"] == "no-store"


async def test_cos_missing_object_local_fallback_supports_range(audio_proxy, monkeypatch):
    async def missing(_key, _config):
        return None

    async def local(_key):
        return b"0123456789", "audio/mpeg"

    monkeypatch.setattr(storage_service, "read_bytes_for_config", missing)
    monkeypatch.setattr(storage_service, "read_local_bytes", local)
    async with AsyncClient(transport=ASGITransport(app=audio_proxy), base_url="http://test") as client:
        response = await client.get("/uploads/voices/1/current.mp3", headers={"Range": "bytes=0-1"})
    assert response.status_code == 206
    assert response.content == b"01"


async def test_range_does_not_bypass_voice_visibility(audio_proxy, monkeypatch):
    async def hidden(_self, _key, _scope):
        return False

    async def unexpected(*_args):
        pytest.fail("Hidden voice must be rejected before fetching bytes")

    monkeypatch.setattr(UploadsStorageMiddleware, "_voice_is_visible", hidden)
    monkeypatch.setattr(storage_service, "read_bytes_for_config", unexpected)
    async with AsyncClient(transport=ASGITransport(app=audio_proxy), base_url="http://test") as client:
        response = await client.get("/uploads/voices/1/current.mp3", headers={"Range": "bytes=0-1"})
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
