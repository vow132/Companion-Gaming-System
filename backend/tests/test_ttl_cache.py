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


async def test_dynamic_cache_keys_and_idle_locks_are_bounded():
    ttl_cache.clear()

    async def compute():
        return 1

    for index in range(500):
        await ttl_cache.get_or_compute(str(index), compute, ttl_seconds=0.01, max_size=20)
        assert len(ttl_cache._values) <= 20
        assert not ttl_cache._locks
        assert not ttl_cache._lock_users
    await asyncio.sleep(0.02)
    await ttl_cache.get_or_compute("last", compute, ttl_seconds=10, max_size=20)
    assert list(ttl_cache._values) == ["last"]


async def test_failed_and_cancelled_compute_release_idle_locks():
    ttl_cache.clear()

    async def broken():
        raise RuntimeError("aggregate failed")

    import pytest

    with pytest.raises(RuntimeError):
        await ttl_cache.get_or_compute("broken", broken, ttl_seconds=60)
    started = asyncio.Event()

    async def blocked():
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(ttl_cache.get_or_compute("cancelled", blocked, ttl_seconds=60))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not ttl_cache._locks and not ttl_cache._lock_users


async def test_clear_during_compute_keeps_single_flight():
    started, finish = asyncio.Event(), asyncio.Event()
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        started.set()
        await finish.wait()
        return 7

    first = asyncio.create_task(ttl_cache.get_or_compute("active", compute, ttl_seconds=60))
    await started.wait()
    ttl_cache.clear()
    second = asyncio.create_task(ttl_cache.get_or_compute("active", compute, ttl_seconds=60))
    finish.set()
    assert await asyncio.gather(first, second) == [7, 7]
    assert calls == 1 and not ttl_cache._locks
