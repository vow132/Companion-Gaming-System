"""Failed local cleanup stays visible and can be retried safely."""

import asyncio
import hashlib
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.storage_migration import STATUS_DONE, STATUS_PURGED, StorageMigration
from app.services import storage_migration, storage_service
from tests.conftest import _session_factory


async def test_delete_local_reports_permission_errors_and_keeps_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    target = tmp_path / "orders" / "blocked.jpg"
    target.parent.mkdir()
    target.write_bytes(b"original-image")
    original_unlink = Path.unlink

    def denied(path, *args, **kwargs):
        if path == target:
            raise PermissionError("simulated locked file")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", denied)
    with pytest.raises(storage_service.StorageError, match="删除失败"):
        await storage_service.delete_local("orders/blocked.jpg")
    assert target.read_bytes() == b"original-image"


async def test_delete_local_missing_file_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    await storage_service.delete_local("orders/already-deleted.jpg")


@pytest.mark.parametrize("original_status", [STATUS_DONE, STATUS_PURGED])
async def test_cleanup_failure_preserves_retry_and_continues_other_files(
    db_session, tmp_path, monkeypatch, original_status
):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(storage_migration, "ITEM_SLEEP_SECONDS", 0)
    payload = b"immutable-image"
    digest = hashlib.sha256(payload).hexdigest()
    directory = tmp_path / "orders"
    directory.mkdir()
    blocked = directory / "blocked.jpg"
    healthy = directory / "healthy.jpg"
    blocked.write_bytes(payload)
    healthy.write_bytes(payload)
    db_session.add_all([
        StorageMigration(rel_path="orders/blocked.jpg", status=original_status, sha256=digest),
        StorageMigration(rel_path="orders/healthy.jpg", status=STATUS_DONE, sha256=digest),
    ])
    await db_session.commit()
    config = storage_service.StorageConfig(mode="COS", bucket="test-media", region="test-region")
    monkeypatch.setattr(storage_service, "get_storage_config", AsyncMock(return_value=config))
    monkeypatch.setattr(storage_service, "content_sha256", AsyncMock(return_value=digest))
    original_unlink = Path.unlink

    def denied(path, *args, **kwargs):
        if path == blocked:
            raise PermissionError("simulated locked file")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", denied)
    await asyncio.wait_for(storage_migration.run_cleanup(_session_factory), timeout=10)
    db_session.expire_all()
    rows = {row.rel_path: row for row in (await db_session.scalars(select(StorageMigration))).all()}
    assert blocked.is_file()
    assert rows["orders/blocked.jpg"].status == STATUS_DONE
    assert not healthy.exists()
    assert rows["orders/healthy.jpg"].status == STATUS_PURGED
    assert storage_migration.cleanup_progress.deleted == 1
    assert storage_migration.cleanup_progress.failed == 1
    assert storage_migration.cleanup_progress.remaining == 1
    assert "删除失败" in storage_migration.cleanup_progress.last_error
    await db_session.commit()

    monkeypatch.setattr(Path, "unlink", original_unlink)
    await asyncio.wait_for(storage_migration.run_cleanup(_session_factory), timeout=10)
    db_session.expire_all()
    rows = {row.rel_path: row for row in (await db_session.scalars(select(StorageMigration))).all()}
    assert not blocked.exists()
    assert rows["orders/blocked.jpg"].status == STATUS_PURGED
    assert storage_migration.cleanup_progress.deleted == 1
    assert storage_migration.cleanup_progress.failed == 0
    assert storage_migration.cleanup_progress.remaining == 0
