"""Bound outstanding COS bytes and continuously reclaim staging objects.

Reservations are charged until the signed URL has expired plus a grace period,
including committed uploads: deleting a staging object does not revoke its URL.
The independent inventory sweep also handles pre-ledger objects and requests
which finish after a reservation was reclaimed.
"""

import hashlib
import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from functools import partial

import anyio
from fastapi import HTTPException
from sqlalchemy import func, select, update

from app.core.security import decrypt_text, encrypt_text
from app.models.direct_upload import DirectUpload, UploadTarget
from app.models.user import User
from app.services import storage_service

logger = logging.getLogger(__name__)
EXPIRES_SECONDS = 600
CLEANUP_GRACE_SECONDS = 3600
MAX_USER_UPLOADS = 10
MAX_USER_BYTES = 50 * 1024 * 1024
MAX_TARGET_BYTES = 1024 * 1024 * 1024
MAX_TARGET_UPLOADS = 1000


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


def target_config(target):
    raw = decrypt_text(target.encrypted_config)
    if not raw:
        raise storage_service.StorageError("暂存清理配置无法解密")
    return storage_service.StorageConfig(**json.loads(raw))


async def register_target(db, config):
    serialized = json.dumps(asdict(config), sort_keys=True)
    target_id = hashlib.sha256(serialized.encode()).hexdigest()
    target = await db.get(UploadTarget, target_id)
    if target is None:
        # Different users may register the same bucket concurrently.
        from sqlalchemy.dialects.mysql import insert

        await db.execute(
            insert(UploadTarget)
            .values(id=target_id, encrypted_config=encrypt_text(serialized), scan_marker="")
            .on_duplicate_key_update(id=target_id)
        )
        target = await db.get(UploadTarget, target_id)
    return target


async def lock_issuer(db, user_id):
    """Always called before target registration and Order/Claim locks."""
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())


async def lock_target(db, target_id):
    """Serialize shared capacity after locking User and before locking Order."""
    await db.execute(select(UploadTarget.id).where(UploadTarget.id == target_id).with_for_update())


async def reserve(db, *, key, user_id, order_id, scope, size, content_type, target, attachment_count):
    """Reserve with User -> Target -> Order/Claim already locked by caller.

    No upstream lock may be acquired here: accept_order uses User -> Order,
    so taking User or Target for the first time after Order can deadlock.
    """
    total_count, total_bytes = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(DirectUpload.size), 0)).where(
                DirectUpload.target_id == target.id
            )
        )
    ).one()
    if total_count >= MAX_TARGET_UPLOADS or total_bytes + size > MAX_TARGET_BYTES:
        raise HTTPException(429, "暂存容量已达上限，请稍后重试")
    rows = list((await db.scalars(select(DirectUpload).where(DirectUpload.user_id == user_id))).all())
    order_rows = [r for r in rows if r.order_id == order_id and r.scope == scope]
    if (
        len(rows) >= MAX_USER_UPLOADS
        or sum(r.size for r in rows) + size > MAX_USER_BYTES
        or len(order_rows) >= 5
        or attachment_count + sum(not r.committed for r in order_rows) >= 5
    ):
        raise HTTPException(429, "暂存图片数量或容量已达上限，请稍后重试")
    now = utcnow()
    upload = DirectUpload(
        object_key=key,
        user_id=user_id,
        order_id=order_id,
        scope=scope,
        size=size,
        content_type=content_type,
        target_id=target.id,
        expires_at=now + timedelta(seconds=EXPIRES_SECONDS),
        cleanup_after=now + timedelta(seconds=EXPIRES_SECONDS + CLEANUP_GRACE_SECONDS),
        committed=False,
    )
    db.add(upload)
    await db.flush()
    return upload


async def _purge_staging_key(key, config, versioning, batch_size):
    if not versioning:
        await storage_service.delete_for_config(key, config)
        return True
    client = storage_service._cos_client(config)
    page = await anyio.to_thread.run_sync(
        partial(client.list_objects_versions, Bucket=config.bucket, Prefix=key, MaxKeys=batch_size)
    )
    # A bounded first-page drain avoids using markers for versions just deleted.
    # A reservation keeps its quota until the exact key has no remaining pages.
    versions = [
        item for item in [*(page.get("Version") or []), *(page.get("DeleteMarker") or [])]
        if item["Key"] == key
    ]
    for item in versions:
        await storage_service.delete_staging_version(key, item["VersionId"], config)
    truncated = str(page.get("IsTruncated", "false")).lower() == "true"
    return not (truncated and versions)


async def cleanup_staging(db, *, now=None, batch_size=100):
    """One bounded tick; failed deletes keep their quota and are retried.

    Caller uses the application-wide singleton job lock. Row locks also make
    independently invoked cleaners safe; deletes are idempotent after crashes.
    """
    now = now or utcnow()
    versioning_states = {}

    async def versioning_for(target, config):
        if target.id not in versioning_states:
            versioning_states[target.id] = await storage_service.bucket_versioning_status(config)
        return versioning_states[target.id]

    config = await storage_service.get_storage_config(db)
    if config.mode == "COS":
        # Enroll the active bucket even before the first new presign: old
        # staging objects from versions without reservations must be swept.
        await register_target(db, config)
        await db.commit()
    keys = list(
        (
            await db.scalars(
                select(DirectUpload.object_key)
                .where(DirectUpload.cleanup_after <= now)
                .order_by(DirectUpload.cleanup_after, DirectUpload.object_key)
                .limit(batch_size)
            )
        ).all()
    )
    deleted = 0
    for key in keys:
        try:
            row = await db.scalar(select(DirectUpload).where(DirectUpload.object_key == key).with_for_update())
            if row is None or row.cleanup_after > now:
                await db.rollback()
                continue
            target = await db.get(UploadTarget, row.target_id)
            cfg = target_config(target)
            finished = await _purge_staging_key(
                key, cfg, await versioning_for(target, cfg), batch_size
            )
            if not finished:
                row.cleanup_after = now + timedelta(seconds=60)
                await db.commit()
                continue
            await db.delete(row)
            await db.commit()
            deleted += 1
        except Exception:
            await db.rollback()
            logger.exception("Direct upload cleanup failed; reservation retained")
            # Move failed rows behind other due work. A revoked old target
            # must not monopolize the bounded batch and starve healthy buckets.
            await db.execute(
                update(DirectUpload)
                .where(DirectUpload.object_key == key)
                .values(cleanup_after=now + timedelta(seconds=60))
            )
            await db.commit()
    targets = list((await db.scalars(select(UploadTarget.id))).all())
    for target_id in targets:
        try:
            target = await db.get(UploadTarget, target_id)
            cfg = target_config(target)
            client = storage_service._cos_client(cfg)
            marker = target.scan_marker
            versioning = await versioning_for(target, cfg)
            if versioning:
                page = await anyio.to_thread.run_sync(
                    partial(
                        client.list_objects_versions, Bucket=cfg.bucket, Prefix="staging/",
                        KeyMarker=marker, VersionIdMarker=target.scan_version_marker,
                        MaxKeys=batch_size,
                    )
                )
                objects = [*(page.get("Version") or []), *(page.get("DeleteMarker") or [])]
            else:
                page = await anyio.to_thread.run_sync(
                    partial(client.list_objects, Bucket=cfg.bucket, Prefix="staging/", Marker=marker, MaxKeys=batch_size)
                )
                objects = page.get("Contents") or []
            for obj in objects:
                modified = datetime.fromisoformat(obj["LastModified"].replace("Z", "+00:00"))
                modified = modified.astimezone(UTC).replace(tzinfo=None)
                if modified <= now - timedelta(seconds=CLEANUP_GRACE_SECONDS):
                    if versioning:
                        await storage_service.delete_staging_version(obj["Key"], obj["VersionId"], cfg)
                    else:
                        await storage_service.delete_for_config(obj["Key"], cfg)
            truncated = str(page.get("IsTruncated", "false")).lower() == "true"
            next_marker = (page.get("NextKeyMarker") if versioning else page.get("NextMarker")) or ""
            next_version = (page.get("NextVersionIdMarker") or "") if versioning else ""
            if truncated and (
                not next_marker or (next_marker, next_version) == (marker, target.scan_version_marker)
            ):
                raise storage_service.StorageError("暂存对象清单分页无效")
            target.scan_marker = next_marker if truncated else ""
            target.scan_version_marker = next_version if truncated else ""
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Staging inventory cleanup failed; cursor retained for retry")
    return deleted
