"""Run via docker exec -i BACKEND python -; emit metadata, never URLs or keys.

After a session-local read-only setting, only SELECT statements execute. This
reports known cached signatures, not Tencent CAM credential status.
"""
# ruff: noqa: UP017 -- The host entry point supports Python 3.10 as well as 3.12.

import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

PRIVATE_PREFIXES = ("orders/", "deliveries/", "chat/", "withdrawals/", "aftersales/", "booster-proof-")


def is_private_key(object_key):
    if not isinstance(object_key, str):
        return False
    key = object_key if object_key.startswith(PRIVATE_PREFIXES) else object_key.split("/", 1)[-1]
    return key.startswith(PRIVATE_PREFIXES)


def signature_metadata(url):
    """Return just the public key ID hash and the actual signed end time."""
    try:
        fields = parse_qs(urlsplit(url).query, strict_parsing=True, max_num_fields=64)
        key_ids = fields.get("q-ak", [])
        ranges = fields.get("q-sign-time", [])
        if len(key_ids) != 1 or not key_ids[0] or len(ranges) != 1:
            return None
        if not re.fullmatch(r"[0-9]{1,12};[0-9]{1,12}", ranges[0]):
            return None
        start, end = map(int, ranges[0].split(";"))
        if end < start or end > 253402300799:
            return None
        return hashlib.sha256(key_ids[0].encode()).hexdigest(), end
    except (TypeError, ValueError, AttributeError):
        return None


def record_signature(groups, object_key, url, now):
    """Count known private capabilities; return 1 for metadata we cannot assess."""
    if not is_private_key(object_key):
        return 0
    metadata = signature_metadata(url)
    if metadata is None:
        return 1
    identity, expiry = metadata
    if expiry <= now:
        return 0
    group = groups.setdefault(
        identity,
        {
            "key_id_hash": identity,
            "known_private_capabilities": 0,
            "legacy_long_lived": 0,
            "max_expires_at": 0,
        },
    )
    group["known_private_capabilities"] += 1
    group["legacy_long_lived"] += int(expiry > now + 300)
    group["max_expires_at"] = max(group["max_expires_at"], expiry)
    group["max_expires_at_utc"] = datetime.fromtimestamp(group["max_expires_at"], timezone.utc).isoformat()
    return 0


async def main():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings
    from app.core.security import decrypt_text

    engine = create_async_engine(settings.DB_URL, echo=False)
    observed = datetime.now(timezone.utc)
    groups = {}
    current_hash = None
    current_status = "NOT_CONFIGURED"
    incomplete = 0
    storage_mode = None
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SET SESSION TRANSACTION READ ONLY"))
            await connection.commit()
            setting = (
                await connection.execute(text("SELECT storage_mode, cos_secret_id FROM site_settings WHERE id=1"))
            ).first()
            if setting:
                storage_mode = setting.storage_mode
                if setting.cos_secret_id:
                    # The database stores ciphertext; URL q-ak contains the real
                    # key ID. Emit only its hash, never the decrypted identifier.
                    decrypted = decrypt_text(setting.cos_secret_id)
                    current_status = "OBSERVED" if decrypted else "UNKNOWN"
                    if decrypted:
                        current_hash = hashlib.sha256(decrypted.encode()).hexdigest()
            # Inspect all retained cache rows: q-sign-time is authoritative even
            # when cache expire_at was shortened after the URL was issued.
            rows = await connection.stream(text("SELECT object_key, url FROM signed_url_cache"))
            async for row in rows:
                incomplete += record_signature(groups, row.object_key, row.url, observed.timestamp())
            await connection.rollback()
        print(
            json.dumps(
                {
                    "version": 1,
                    "status": "OBSERVED",
                    "observed_at": observed.isoformat(),
                    "storage_mode": storage_mode,
                    "current_key_id_hash": current_hash,
                    "current_key_id_status": current_status,
                    "keys": sorted(groups.values(), key=lambda row: row["key_id_hash"]),
                    "unparsed_private_records": incomplete,
                    "limitation": "Retained cached capability metadata does not establish provider credential status or cover uncached URLs.",
                },
                sort_keys=True,
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as error:
        print(json.dumps({"version": 1, "error": type(error).__name__, "status": "UNKNOWN"}))
        raise SystemExit(2) from None
