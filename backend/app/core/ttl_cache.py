"""Bounded short-lived aggregate cache, with optional Redis sharing."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.core import redis_client
from app.core.config import settings

logger = logging.getLogger(__name__)
MAX_SIZE = 1024
REDIS_TIMEOUT_SECONDS = 0.5
_values: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_locks: dict[str, asyncio.Lock] = {}
_lock_users: dict[str, int] = {}
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


def _encode(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"__cache_type__": "datetime", "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"__cache_type__": "decimal", "value": str(value)}
    if hasattr(value, "_mapping"):
        return {"__cache_type__": "row", "value": _encode(dict(value._mapping))}
    if isinstance(value, SimpleNamespace):
        return {"__cache_type__": "row", "value": _encode(vars(value))}
    if isinstance(value, tuple):
        return {"__cache_type__": "tuple", "value": [_encode(item) for item in value]}
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {key: _encode(item) for key, item in value.items()}
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if isinstance(value, dict):
        kind = value.get("__cache_type__")
        if kind == "datetime":
            return datetime.fromisoformat(value["value"])
        if kind == "decimal":
            return Decimal(value["value"])
        if kind == "tuple":
            return tuple(_decode(item) for item in value["value"])
        if kind == "row":
            return SimpleNamespace(**_decode(value["value"]))
        return {key: _decode(item) for key, item in value.items()}
    return value


def _prune(now: float, max_size: int) -> None:
    for key, (expires, _) in list(_values.items()):
        if expires <= now:
            _values.pop(key, None)
    while len(_values) > max_size:
        _values.popitem(last=False)


async def _redis_call(operation: Awaitable[Any]) -> Any:
    return await asyncio.wait_for(operation, REDIS_TIMEOUT_SECONDS)


def _shared_hit(raw: str | bytes | None, ttl: float) -> tuple[Any, float] | None:
    if raw is None:
        return None
    payload = json.loads(raw)
    remaining = min(ttl, float(payload["expires_at"]) - time.time())
    if remaining <= 0:
        return None
    return _decode(payload["value"]), remaining


async def _shared_compute(key: str, compute: Callable[[], Awaitable[Any]], ttl: float) -> tuple[Any, float]:
    client = redis_client.get_redis()
    if client is None:
        return await compute(), ttl
    # Versioned JSON envelope permits rolling deployment and carries the
    # original deadline, so a worker's L1 cannot extend a shared 2s snapshot.
    cache_key = redis_client.key("aggregate", "v2", key)
    lock_key = redis_client.key("aggregate_lock", "v2", key)
    token = uuid.uuid4().hex
    acquired = False
    try:
        hit = _shared_hit(await _redis_call(client.get(cache_key)), ttl)
        if hit is not None:
            return hit
        acquired = bool(await _redis_call(client.set(lock_key, token, nx=True, px=10_000)))
        if not acquired:
            # The lease is bounded even if the building worker dies.
            deadline = time.monotonic() + min(2.0, ttl)
            while time.monotonic() < deadline:
                await asyncio.sleep(0.05)
                hit = _shared_hit(await _redis_call(client.get(cache_key)), ttl)
                if hit is not None:
                    return hit
            return await compute(), ttl
    except Exception:
        logger.warning("Redis aggregate cache unavailable; using local cache", exc_info=True)
        return await compute(), ttl
    try:
        value = await compute()
        local_deadline = time.monotonic() + ttl
        try:
            payload = json.dumps({"expires_at": time.time() + ttl, "value": _encode(value)},
                                 ensure_ascii=False, separators=(",", ":"))
            await _redis_call(client.set(cache_key, payload, px=max(1, math.ceil(ttl * 1000))))
        except Exception:
            logger.warning("Redis aggregate cache write failed", exc_info=True)
        return value, max(0.0, local_deadline - time.monotonic())
    finally:
        if acquired:
            try:
                await _redis_call(client.eval(_RELEASE, 1, lock_key, token))
            except Exception:
                logger.warning("Redis aggregate cache lease release failed", exc_info=True)


async def get_or_compute(
    key: str,
    compute: Callable[[], Awaitable[Any]],
    ttl_seconds: float | None = None,
    *,
    shared: bool = False,
    max_size: int = MAX_SIZE,
) -> Any:
    ttl = float(settings.AGGREGATE_CACHE_SECONDS if ttl_seconds is None else ttl_seconds)
    if ttl <= 0 or max_size <= 0:
        return await compute()
    now = time.monotonic()
    _prune(now, max_size)
    hit = _values.get(key)
    if hit is not None:
        _values.move_to_end(key)
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    _lock_users[key] = _lock_users.get(key, 0) + 1
    try:
        async with lock:
            hit = _values.get(key)
            if hit is not None and hit[0] > time.monotonic():
                _values.move_to_end(key)
                return hit[1]
            if shared:
                value, remaining = await _shared_compute(key, compute, ttl)
            else:
                value, remaining = await compute(), ttl
            _values[key] = (time.monotonic() + remaining, value)
            _values.move_to_end(key)
            _prune(time.monotonic(), max_size)
            return value
    finally:
        users = _lock_users[key] - 1
        if users:
            _lock_users[key] = users
        else:
            _lock_users.pop(key, None)
            _locks.pop(key, None)


def clear() -> None:
    """Clear local values without detaching locks used by active callers."""
    _values.clear()
    for key in list(_locks):
        if not _lock_users.get(key):
            _locks.pop(key, None)
