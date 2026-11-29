"""聚合结果短 TTL 缓存：命中时不重复计算，并发未命中只计算一次。"""

import asyncio

from app.core import ttl_cache
from app.core.config import settings


async def test_cache_hits_and_coalesces_concurrent_misses(monkeypatch):
    monkeypatch.setattr(settings, "AGGREGATE_CACHE_SECONDS", 60)
    ttl_cache.clear()
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"rank": [1, 2, 3]}

    results = await asyncio.gather(*(ttl_cache.get_or_compute("k", compute) for _ in range(5)))
    assert calls == 1
    assert all(r == {"rank": [1, 2, 3]} for r in results)
    await ttl_cache.get_or_compute("k", compute)
    assert calls == 1
    ttl_cache.clear()


async def test_cache_disabled_when_ttl_zero(monkeypatch):
    monkeypatch.setattr(settings, "AGGREGATE_CACHE_SECONDS", 0)
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        return calls

    assert await ttl_cache.get_or_compute("k2", compute) == 1
    assert await ttl_cache.get_or_compute("k2", compute) == 2
