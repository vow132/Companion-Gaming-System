"""进程内短 TTL 缓存：给全站共享、允许几十秒延迟的聚合结果用（排行榜等）。

多 worker 时各进程各缓存一份，最多带来一个 TTL 的不一致，可以接受；
相比每次请求都对整张订单表做聚合，数据库压力下降两到三个数量级。
同一个键的并发未命中只计算一次（其余等待同一个结果），避免缓存击穿。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.config import settings

_values: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def get_or_compute(
    key: str,
    compute: Callable[[], Awaitable[Any]],
    ttl_seconds: float | None = None,
) -> Any:
    ttl = float(settings.AGGREGATE_CACHE_SECONDS if ttl_seconds is None else ttl_seconds)
    if ttl <= 0:
        return await compute()
    now = time.monotonic()
    hit = _values.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _values.get(key)
        if hit is not None and hit[0] > time.monotonic():
            return hit[1]
        value = await compute()
        _values[key] = (time.monotonic() + ttl, value)
        return value


def clear() -> None:
    _values.clear()
    _locks.clear()
