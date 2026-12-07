"""Explicit HTTP test-mode compatibility without weakening production cookies."""
from datetime import datetime

import pytest
from starlette.requests import Request

from app.api.endpoints.admin_backup import _download_cookie_secure
from app.core.config import settings
from app.models.database_backup import DatabaseBackup, STATUS_SUCCESS
from app.services import storage_service
from tests.conftest import auth_header


@pytest.mark.parametrize("debug,scheme,forwarded,expected", [
    (False, "http", None, True),
    (True, "http", None, False),
    (False, "https", None, True),
    (True, "https", None, True),
    (True, "http", "https", True),
])
def test_http_lan_cookie_requires_explicit_debug_mode(monkeypatch, debug, scheme, forwarded, expected):
    monkeypatch.setattr(settings, "DEBUG", debug)
    headers = [(b"x-forwarded-proto", forwarded.encode())] if forwarded else []
    request = Request({"type": "http", "method": "POST", "scheme": scheme,
                       "server": ("192.168.31.29", 80), "path": "/", "headers": headers})
    assert _download_cookie_secure(request) is expected


async def test_http_lan_browser_download_works_only_in_debug(raw_client, client, admin_user, db_session, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG", True)
    record = DatabaseBackup(status=STATUS_SUCCESS, started_at=datetime(2026, 12, 7),
                            object_key="db-backups/lan-test.sql.gz", size_bytes=6)
    db_session.add(record)
    await db_session.commit()
    config = storage_service.StorageConfig(mode="COS", secret_id="test", secret_key="test", bucket="test-123", region="test")

    async def configured(*args, **kwargs):
        return config

    async def streamed(*args, **kwargs):
        return iter([b"gzdata"]), 6

    monkeypatch.setattr(storage_service, "get_backup_config", configured)
    monkeypatch.setattr(storage_service, "open_stream_for_config", streamed)
    base = "http://192.168.31.29/api/v1/admin/backup"
    response = await raw_client.post(f"{base}/runs/{record.id}/download-link", headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "; Secure" not in response.headers["set-cookie"]
    downloaded = await raw_client.get(base + "/download")
    assert downloaded.status_code == 200 and downloaded.content == b"gzdata"
    assert (await raw_client.get(base + "/download")).status_code == 403
