"""Claim overload is a conflict; Redis admission never awards a claim."""

import asyncio
import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core import redis_client
from app.services import claim_cache_service
from app.services.order_service import OrderService


@pytest.mark.parametrize("reason", ["订单接单人数已满", "订单已被其他代练接单"])
def test_taken_order_is_conflict_in_mysql_too(reason):
    assert OrderService._accept_rejection_status(reason) == 409


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="requires explicit dedicated test Redis URL")
async def test_real_lua_bounds_first_wave_and_releases(monkeypatch):
    import redis.asyncio as redis

    client = redis.Redis.from_url(os.environ["TEST_REDIS_URL"], decode_responses=True)
    monkeypatch.setattr(redis_client, "get_redis", lambda: client)
    order_id = uuid4().int % 10**12
    try:
        results = await asyncio.gather(*(claim_cache_service.acquire_admission(order_id, 2) for _ in range(100)))
        admitted = [token for allowed, token in results if allowed]
        assert len(admitted) == 6
        assert sum(not allowed for allowed, _ in results) == 94
        for token in admitted:
            await claim_cache_service.release_admission(order_id, token)
        allowed, token = await claim_cache_service.acquire_admission(order_id, 2)
        assert allowed and token
        await claim_cache_service.release_admission(order_id, token)
    finally:
        await client.delete(redis_client.key("order", "claim_admission", order_id))
        await client.aclose()


async def test_admission_redis_fault_falls_back_to_mysql(monkeypatch):
    class Broken:
        async def eval(self, *args):
            raise ConnectionError("down")

    monkeypatch.setattr(redis_client, "get_redis", lambda: Broken())
    assert await claim_cache_service.acquire_admission(9, 1) == (True, None)
    await claim_cache_service.release_admission(9, None)


@pytest.mark.parametrize("finish", ["close", "commit", "rollback"])
def test_sync_transaction_end_without_event_loop_discards_admission_leases(monkeypatch, finish):
    with pytest.raises(RuntimeError, match="no running event loop"):
        asyncio.get_running_loop()
    release = AsyncMock()
    monkeypatch.setattr(claim_cache_service, "release_admission", release)
    session = Session()
    session.begin()
    session.info["claim_admission_leases"] = [(42, "lease-a"), (42, "lease-b")]

    getattr(session, finish)()

    assert "claim_admission_leases" not in session.info
    release.assert_not_called()
    session.close()


async def test_transaction_end_with_event_loop_releases_each_admission(monkeypatch):
    release = AsyncMock()
    monkeypatch.setattr(claim_cache_service, "release_admission", release)
    before = set(claim_cache_service._ADMISSION_TASKS)
    session = Session()
    session.begin()
    session.info["claim_admission_leases"] = [(42, "lease-a"), (43, "lease-b")]

    session.close()
    await asyncio.gather(*(claim_cache_service._ADMISSION_TASKS - before))

    assert "claim_admission_leases" not in session.info
    assert release.await_count == 2
    release.assert_any_await(42, "lease-a")
    release.assert_any_await(43, "lease-b")
