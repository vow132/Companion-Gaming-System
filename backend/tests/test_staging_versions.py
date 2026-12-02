"""Versioned buckets use validated uploads and reclaim every staging version."""

from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models.direct_upload import DirectUpload
from app.services import direct_upload_service as staging
from app.services import storage_service as storage
from tests.conftest import auth_header
from tests import test_direct_upload

fake_cos = test_direct_upload.fake_cos
publisher = test_direct_upload.publisher
original_presign_put = storage.presign_put


def config():
    return storage.StorageConfig(mode="COS", bucket="test-1250000000", region="ap-guangzhou", secret_id="test", secret_key="test")


@pytest.mark.parametrize("state", ["Enabled", "Suspended"])
async def test_versioned_bucket_does_not_issue_replayable_url(monkeypatch, state):
    client = Mock()
    client.get_bucket_versioning.return_value = {"Status": state}
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: client)
    result = await storage.presign_put("staging/orders/1/1/test.png", "image/png", None, size=20, config=config())
    assert result is None
    client.get_presigned_url.assert_not_called()


async def test_unversioned_bucket_keeps_signed_direct_upload(monkeypatch):
    client = Mock()
    client.get_bucket_versioning.return_value = {}
    client.get_presigned_url.return_value = "https://example.invalid/upload"
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: client)
    assert await storage.presign_put("staging/orders/1/1/test.png", "image/png", None, size=20, config=config())
    assert client.get_presigned_url.call_args.kwargs["Headers"]["Content-Length"] == "20"


async def test_missing_versioning_permission_falls_back_without_signature(monkeypatch):
    client = Mock()
    client.get_bucket_versioning.side_effect = RuntimeError("denied")
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: client)
    assert await storage.presign_put("staging/test.png", "image/png", None, size=20, config=config()) is None
    client.get_presigned_url.assert_not_called()


async def test_staging_version_delete_uses_explicit_version_id(monkeypatch):
    client = Mock()
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: client)
    await storage.delete_staging_version("staging/test.png", "null", config())
    client.delete_object.assert_called_once_with(Bucket=config().bucket, Key="staging/test.png", VersionId="null")
    with pytest.raises(storage.StorageError):
        await storage.delete_staging_version("orders/test.png", "v1", config())


@pytest.mark.parametrize("state", ["Enabled", "Suspended", "denied"])
async def test_versioned_presign_falls_back_to_validated_api_upload(
    client, publisher, fake_cos, db_session, monkeypatch, state,
):
    order = await test_direct_upload._create_order(client, publisher)

    async def versioning(cfg):
        if state == "denied":
            raise storage.StorageError("denied")
        return state

    monkeypatch.setattr(storage, "presign_put", original_presign_put)
    monkeypatch.setattr(storage, "bucket_versioning_status", versioning)
    response = await client.post("/uploads/presign", json={
        "scope": "order_attachment", "order_id": order["id"], "filename": "a.png",
        "content_type": "image/png", "size": 100,
    }, headers=auth_header(publisher))
    assert response.status_code == 409, response.text
    assert await db_session.scalar(select(func.count()).select_from(DirectUpload)) == 0

    png = BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")
    endpoint = f"/orders/{order['id']}/attachments"
    uploaded = await client.post(endpoint, files={"attachment": ("a.png", png.getvalue(), "image/png")},
                                 headers=auth_header(publisher))
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["url"].startswith(f"/uploads/orders/{order['id']}/")
    invalid = await client.post(endpoint, files={"attachment": ("a.png", b"not an image", "image/png")},
                                headers=auth_header(publisher))
    assert invalid.status_code == 400, invalid.text


async def test_versioned_reservation_retains_quota_until_all_pages_deleted(
    client, publisher, fake_cos, db_session, monkeypatch,
):
    order = await test_direct_upload._create_order(client, publisher)
    response = await client.post("/uploads/presign", json={
        "scope": "order_attachment", "order_id": order["id"], "filename": "a.png",
        "content_type": "image/png", "size": fake_cos["size"],
    }, headers=auth_header(publisher))
    assert response.status_code == 200, response.text
    key = response.json()["key"]
    row = await db_session.get(DirectUpload, key)
    row.cleanup_after = staging.utcnow() - timedelta(seconds=1)
    await db_session.commit()
    versions = ["v1", "v2", "null"]

    async def versioning(cfg):
        return "Enabled"

    def listing(**kw):
        if kw["Prefix"] == "staging/":
            return {"Version": [], "DeleteMarker": [], "IsTruncated": "false"}
        assert kw["Prefix"] == key
        page = versions[:kw["MaxKeys"]]
        return {"Version": [{"Key": key, "VersionId": v} for v in page], "IsTruncated": str(len(versions) > len(page)).lower()}

    async def delete(key_arg, version, cfg):
        assert key_arg == key
        versions.remove(version)

    monkeypatch.setattr(storage, "bucket_versioning_status", versioning)
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: SimpleNamespace(list_objects_versions=listing))
    monkeypatch.setattr(storage, "delete_staging_version", delete)
    now = staging.utcnow()
    assert await staging.cleanup_staging(db_session, now=now, batch_size=2) == 0
    assert await db_session.get(DirectUpload, key) is not None
    assert versions == ["null"]
    assert await staging.cleanup_staging(db_session, now=now + timedelta(seconds=61), batch_size=2) == 1
    assert await db_session.get(DirectUpload, key) is None
    assert versions == []


async def test_version_inventory_tracks_two_markers_and_retries_failures(
    fake_cos, db_session, monkeypatch,
):
    now = staging.utcnow()
    old = (now - timedelta(hours=2)).isoformat() + "Z"
    fresh = now.isoformat() + "Z"
    deleted = []
    requests = []
    fail = True

    async def versioning(cfg):
        return "Suspended"

    def listing(**kw):
        requests.append((kw["KeyMarker"], kw["VersionIdMarker"]))
        if kw["VersionIdMarker"] == "v2":
            return {"DeleteMarker": [{"Key": "staging/old.png", "VersionId": "marker", "LastModified": old}], "IsTruncated": "false"}
        return {
            "Version": [
                {"Key": "staging/old.png", "VersionId": "v1", "LastModified": old},
                {"Key": "staging/old.png", "VersionId": "v2", "LastModified": fresh},
            ],
            "IsTruncated": "true", "NextKeyMarker": "staging/old.png", "NextVersionIdMarker": "v2",
        }

    async def delete(key, version, cfg):
        if fail:
            raise storage.StorageError("temporary denial")
        deleted.append((key, version))

    monkeypatch.setattr(storage, "bucket_versioning_status", versioning)
    monkeypatch.setattr(storage, "_cos_client", lambda cfg: SimpleNamespace(list_objects_versions=listing))
    monkeypatch.setattr(storage, "delete_staging_version", delete)
    await staging.cleanup_staging(db_session, now=now)
    fail = False
    await staging.cleanup_staging(db_session, now=now)
    await staging.cleanup_staging(db_session, now=now)
    assert requests == [("", ""), ("", ""), ("staging/old.png", "v2")]
    assert deleted == [("staging/old.png", "v1"), ("staging/old.png", "marker")]
