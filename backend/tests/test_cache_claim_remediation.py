"""Real transactions and Redis fault tests for wallet caches and claim hints."""

import asyncio
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import redis_client, transaction_cache, ttl_cache
from app.core.config import settings
from app.db import session as db_module
from app.models.order import ClaimStatus, Order, OrderClaim
from app.models.order_tip import OrderTip
from app.models.user import User, UserRole
from app.models.wallet import WalletTransaction, WalletTransactionType
from app.services import claim_cache_service
from app.services.order_service import OrderService
from app.services.wallet_service import WalletService


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.failed = False
        self.deletes = []
        self.admissions = {}

    async def zrem(self, key, token):
        self.admissions.setdefault(key, set()).discard(token)
        return 1

    async def get(self, key):
        if self.failed:
            raise ConnectionError("redis down")
        return self.values.get(key)

    async def set(self, key, value, **kwargs):
        if self.failed:
            raise ConnectionError("redis down")
        if kwargs.get("nx") and key in self.values:
            return False
        self.values[key] = value
        return True

    async def delete(self, key):
        if self.failed:
            raise ConnectionError("redis down")
        self.deletes.append(key)
        return self.values.pop(key, None) is not None

    async def eval(self, script, count, key, *args):
        if self.failed:
            raise ConnectionError("redis down")
        if script == claim_cache_service._ADMISSION:
            token, limit, _ttl = args
            leases = self.admissions.setdefault(key, set())
            if len(leases) >= limit:
                return 0
            leases.add(token)
            return 1
        if script == claim_cache_service._NEW_GENERATION:
            token, _ttl = args
            self.values[key] = token
            return token
        if script == claim_cache_service._IS_FULL:
            return int(self.values.get(key) is not None and self.values.get(key) == self.values.get(args[0]))
        if script == claim_cache_service._UPDATE:
            generation_key, generation, full, _ttl = args
            if self.values.get(generation_key) != generation:
                return 0
            if full == "1":
                self.values[key] = generation
            else:
                await self.delete(key)
            return 1
        token = args[0]
        if self.values.get(key) == token:
            return await self.delete(key)
        return 0


@pytest.fixture
def cache_redis(monkeypatch):
    client = MemoryRedis()
    monkeypatch.setattr(redis_client, "get_redis", lambda: client)
    return client


async def make_wallet(db):
    user = User(email="cache-wallet@example.com", username="CacheWallet", hashed_password="unused")
    db.add(user)
    await db.flush()
    wallet = await WalletService(db).get_or_create_wallet(user.id)
    await db.commit()
    return wallet


async def make_order(db, count=1):
    publisher = User(email="cache-publisher@example.com", username="CachePublisher", hashed_password="unused", role=UserRole.ADMIN)
    boosters = [User(email=f"cache-booster-{index}@example.com", username=f"CacheBooster{index}",
                     hashed_password="unused", role=UserRole.BOOSTER) for index in range(count)]
    db.add_all([publisher, *boosters])
    await db.flush()
    order = Order(user_id=publisher.id, title="Cache race", game_name="王者荣耀", current_rank="钻石",
                  target_rank="王者", price=Decimal("100.00"), max_claims=1)
    db.add(order)
    await db.commit()
    return order, boosters


async def test_shared_cache_preserves_types_and_survives_local_worker_restart(cache_redis):
    value = [(datetime.now(UTC), None, 7, Decimal("1.20"))]
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        return value

    assert await ttl_cache.get_or_compute("hall_open_rows", compute, ttl_seconds=60, shared=True) == value
    ttl_cache.clear()
    assert await ttl_cache.get_or_compute("hall_open_rows", compute, ttl_seconds=60, shared=True) == value
    assert calls == 1
    row = SimpleNamespace(user_id=7, amount=Decimal("5.20"), first_claim_at=datetime.now(UTC))

    async def ranking():
        return [row]

    await ttl_cache.get_or_compute("booster_leaderboard:all", ranking, ttl_seconds=60, shared=True)
    ttl_cache.clear()
    result = await ttl_cache.get_or_compute("booster_leaderboard:all", ranking, ttl_seconds=60, shared=True)
    assert vars(result[0]) == vars(row)


async def test_shared_cache_redis_failure_keeps_local_single_flight(cache_redis):
    cache_redis.failed = True
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return 9

    result = await asyncio.gather(*(ttl_cache.get_or_compute("hot", compute, ttl_seconds=60, shared=True) for _ in range(20)))
    assert result == [9] * 20 and calls == 1


async def test_shared_hit_does_not_extend_original_snapshot_deadline(cache_redis, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(ttl_cache.time, "time", lambda: clock[0])
    monotonic = [20.0]
    monkeypatch.setattr(ttl_cache.time, "monotonic", lambda: monotonic[0])
    calls = 0

    async def compute():
        nonlocal calls
        calls += 1
        return calls

    assert await ttl_cache.get_or_compute("hall_open_rows", compute, ttl_seconds=2, shared=True) == 1
    ttl_cache.clear()
    clock[0], monotonic[0] = 101.5, 21.5
    assert await ttl_cache.get_or_compute("hall_open_rows", compute, ttl_seconds=2, shared=True) == 1
    assert ttl_cache._values["hall_open_rows"][0] == 22.0
    clock[0], monotonic[0] = 102.1, 22.1
    assert await ttl_cache.get_or_compute("hall_open_rows", compute, ttl_seconds=2, shared=True) == 2


async def test_wallet_cache_hit_and_recharge_reversal_invalidation(db_session, cache_redis, monkeypatch):
    wallet = await make_wallet(db_session)
    service = WalletService(db_session)
    original = service._compute_wallet_spending_summary
    calls = 0

    async def compute(wallet_id):
        nonlocal calls
        calls += 1
        return await original(wallet_id)

    monkeypatch.setattr(service, "_compute_wallet_spending_summary", compute)
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("0.00"), Decimal("0.00"))
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("0.00"), Decimal("0.00"))
    assert calls == 1
    await service.credit(wallet, amount=Decimal("100.00"), tx_type=WalletTransactionType.RECHARGE)
    # The writer sees its pending ledger, but does not publish it to others.
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("100.00"), Decimal("0.00"))
    assert json.loads(cache_redis.values[redis_client.key("wallet", "spending_summary", wallet.id)])["recharged"] == "0.00"
    await db_session.commit()
    assert redis_client.key("wallet", "spending_summary", wallet.id) not in cache_redis.values
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("100.00"), Decimal("0.00"))
    await service._apply(wallet, tx_type=WalletTransactionType.RECHARGE_REVERSAL,
                         amount=Decimal("-30.00"), available_delta=Decimal("-30.00"))
    await db_session.commit()
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("70.00"), Decimal("0.00"))


async def test_wallet_rollback_never_publishes_pending_summary(db_session, cache_redis):
    wallet = await make_wallet(db_session)
    wallet_id = wallet.id
    service = WalletService(db_session)
    await service.get_wallet_spending_summary(wallet_id)
    await service.credit(wallet, amount=Decimal("100.00"), tx_type=WalletTransactionType.RECHARGE)
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("100.00"), Decimal("0.00"))
    await db_session.rollback()
    assert wallet_id not in db_session.info.get(transaction_cache.DIRTY_WALLETS, set())
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("0.00"), Decimal("0.00"))


async def test_lost_invalidation_is_rejected_by_durable_ledger_version(db_session, cache_redis):
    wallet = await make_wallet(db_session)
    service = WalletService(db_session)
    await service.get_wallet_spending_summary(wallet.id)
    # Import/legacy writes can bypass the normal mutation primitive. The
    # version guard also covers a cache invalidation lost during Redis outage.
    db_session.add(WalletTransaction(wallet_id=wallet.id, type=WalletTransactionType.RECHARGE,
                                     amount=Decimal("31.20"), balance_before=0, balance_after=Decimal("31.20")))
    await db_session.commit()
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("31.20"), Decimal("0.00"))


@pytest.mark.parametrize("tx_type,amount,expected", [
    (WalletTransactionType.ORDER_PAYMENT, "-80", "80.00"),
    (WalletTransactionType.SERVICE_FEE_SETTLE, "-10", "10.00"),
    (WalletTransactionType.COUPON_SUBSIDY, "5", "0.00"),
    (WalletTransactionType.COUPON_SUBSIDY_REVERSAL, "-5", "5.00"),
    (WalletTransactionType.AFTERSALE_REFUND, "30", "0.00"),
])
async def test_summary_mutation_types_invalidate_and_match_original(db_session, cache_redis, tx_type, amount, expected):
    wallet = await make_wallet(db_session)
    service = WalletService(db_session)
    await service.get_wallet_spending_summary(wallet.id)
    await service._apply(wallet, tx_type=tx_type, amount=Decimal(amount), available_delta=Decimal("0.00"))
    await db_session.commit()
    key = redis_client.key("wallet", "spending_summary", wallet.id)
    assert key not in cache_redis.values
    summary = await service.get_wallet_spending_summary(wallet.id)
    assert summary == await service._compute_wallet_spending_summary(wallet.id)
    assert summary[1] == Decimal(expected)


async def test_cache_failure_cannot_fail_a_committed_wallet_operation(db_session, cache_redis):
    wallet = await make_wallet(db_session)
    service = WalletService(db_session)
    await service.credit(wallet, amount=Decimal("100.00"), tx_type=WalletTransactionType.RECHARGE)
    cache_redis.failed = True
    await db_session.commit()
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("100.00"), Decimal("0.00"))


async def test_tip_payment_invalidates_summary_with_real_tip_context(db_session, cache_redis):
    wallet = await make_wallet(db_session)
    recipient = User(email="cache-tip@example.com", username="CacheTip", hashed_password="unused", role=UserRole.BOOSTER)
    order = Order(user_id=wallet.user_id, title="Cache tip", game_name="王者荣耀", current_rank="钻石",
                  target_rank="王者", price=Decimal("100.00"))
    db_session.add_all([recipient, order])
    await db_session.flush()
    tip = OrderTip(order_id=order.id, sender_id=wallet.user_id, recipient_id=recipient.id,
                   sender_name="CacheWallet", recipient_name="CacheTip", amount=Decimal("10.00"),
                   service_fee=Decimal("0.00"), idempotency_key=str(uuid4()), fingerprint="cache-tip")
    db_session.add(tip)
    service = WalletService(db_session)
    await service.credit(wallet, amount=Decimal("100.00"), tx_type=WalletTransactionType.ADMIN_ADJUST)
    await db_session.commit()
    await service.get_wallet_spending_summary(wallet.id)
    await service._apply(wallet, tx_type=WalletTransactionType.TIP_PAYMENT, amount=Decimal("-10.00"),
                         available_delta=Decimal("-10.00"), order_id=order.id, tip_id=tip.id)
    await db_session.commit()
    assert redis_client.key("wallet", "spending_summary", wallet.id) not in cache_redis.values
    assert await service.get_wallet_spending_summary(wallet.id) == (Decimal("0.00"), Decimal("10.00"))


async def test_full_claim_hint_rejects_concurrent_requests_before_database(db_session, cache_redis, monkeypatch):
    order, boosters = await make_order(db_session)
    service = OrderService(db_session)
    await service.accept_order(order.id, boosters[0])
    assert not await claim_cache_service.is_full(order.id)
    await db_session.commit()
    assert await claim_cache_service.is_full(order.id)

    async def no_database(*args, **kwargs):
        pytest.fail("full hint must reject before any database lock or query")

    monkeypatch.setattr(db_session, "execute", no_database)

    async def attempt():
        with pytest.raises(HTTPException) as exc:
            await service.accept_order(order.id, boosters[0])
        assert exc.value.status_code == 409
        assert exc.value.detail == "订单接单人数已满"

    await asyncio.gather(*(attempt() for _ in range(100)))


async def test_claim_hint_rollbacks_and_release_effects(db_session, cache_redis):
    order, boosters = await make_order(db_session)
    order_id = order.id
    await OrderService(db_session).accept_order(order_id, boosters[0])
    await db_session.rollback()
    assert not await claim_cache_service.is_full(order_id)
    await claim_cache_service.update_after_commit(db_session, order_id, full=True)
    await db_session.commit()
    assert await claim_cache_service.is_full(order_id)
    await claim_cache_service.update_after_commit(db_session, order_id, full=False)
    await db_session.rollback()
    # A rollback may invalidate a hint generation, causing only a safe miss.
    assert not await claim_cache_service.is_full(order_id)
    await claim_cache_service.update_after_commit(db_session, order_id, full=False)
    await db_session.commit()
    assert not await claim_cache_service.is_full(order_id)


async def test_actual_admin_cancellation_clears_hint_after_commit(db_session, cache_redis):
    order, boosters = await make_order(db_session)
    service = OrderService(db_session)
    await service.accept_order(order.id, boosters[0])
    await db_session.commit()
    assert await claim_cache_service.is_full(order.id)
    await service.cancel_order_by_admin(order.id, reason="管理员取消清理缓存测试")
    await db_session.commit()
    assert not await claim_cache_service.is_full(order.id)
    assert redis_client.key("order", "claim_full", order.id) not in cache_redis.values


async def test_redis_outage_claims_still_use_database(db_session, cache_redis):
    order, boosters = await make_order(db_session)
    cache_redis.failed = True
    accepted = await OrderService(db_session).accept_order(order.id, boosters[0])
    await db_session.commit()
    assert accepted.claim_status == ClaimStatus.FULL
    assert await db_session.scalar(select(func.count(OrderClaim.id)).where(OrderClaim.order_id == order.id)) == 1


async def test_concurrent_mysql_authority_still_allows_one_winner(db_session, cache_redis):
    order, boosters = await make_order(db_session, count=6)

    async def attempt(booster):
        async with db_module.async_session_factory() as db:
            try:
                await OrderService(db).accept_order(order.id, booster)
                await db.commit()
                return 200
            except HTTPException as exc:
                await db.rollback()
                return exc.status_code

    results = await asyncio.gather(*(attempt(booster) for booster in boosters))
    assert results.count(200) == 1
    assert all(code in (200, 400, 409) for code in results)
    assert await db_session.scalar(select(func.count(OrderClaim.id)).where(OrderClaim.order_id == order.id)) == 1


async def test_cache_effects_run_once_and_nested_rollback_discards_only_nested(db_session):
    calls = []

    async def outer():
        calls.append("outer")

    async def nested():
        calls.append("nested")

    await db_session.execute(select(1))
    transaction_cache.after_commit(db_session, "outer", outer)
    savepoint = await db_session.begin_nested()
    transaction_cache.after_commit(db_session, "nested", nested)
    transaction_cache.after_commit(db_session, "outer", nested)
    await savepoint.rollback()
    await db_session.commit()
    await db_session.commit()
    assert calls == ["outer"]


async def test_parent_rollback_discards_committed_child_cache_effects(db_session, cache_redis):
    calls = []

    async def outer():
        calls.append("outer")

    async def child():
        calls.append("rolled-back-child")

    await db_session.execute(select(1))
    transaction_cache.after_commit(db_session, "same-key", outer)
    parent = await db_session.begin_nested()
    nested_child = await db_session.begin_nested()
    transaction_cache.after_commit(db_session, "same-key", child)
    transaction_cache.after_commit(db_session, "child-only", child)
    await claim_cache_service.update_after_commit(db_session, 42, full=True)
    await nested_child.commit()
    assert not calls
    assert not await claim_cache_service.is_full(42)
    await parent.rollback()
    await db_session.commit()
    assert calls == ["outer"]
    assert not await claim_cache_service.is_full(42)
    assert redis_client.key("order", "claim_full", 42) not in cache_redis.values


async def test_parent_rollback_never_publishes_child_wallet_summary(db_session, cache_redis):
    wallet = await make_wallet(db_session)
    wallet_id = wallet.id
    service = WalletService(db_session)
    key = redis_client.key("wallet", "spending_summary", wallet_id)
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("0.00"), Decimal("0.00"))
    parent = await db_session.begin_nested()
    nested_child = await db_session.begin_nested()
    await service.credit(wallet, amount=Decimal("100.00"), tx_type=WalletTransactionType.RECHARGE)
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("100.00"), Decimal("0.00"))
    await nested_child.commit()
    await parent.rollback()
    # The dirty marker conservatively bypasses cache until the outer commit.
    assert wallet_id in db_session.info[transaction_cache.DIRTY_WALLETS]
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("0.00"), Decimal("0.00"))
    assert json.loads(cache_redis.values[key])["recharged"] == "0.00"
    await db_session.commit()
    assert wallet_id not in db_session.info.get(transaction_cache.DIRTY_WALLETS, set())
    assert key not in cache_redis.deletes
    assert await service.get_wallet_spending_summary(wallet_id) == (Decimal("0.00"), Decimal("0.00"))


async def test_late_full_callback_cannot_restore_a_cancelled_hint(db_session, cache_redis, monkeypatch):
    queued = []
    run = transaction_cache._run

    async def delay(effects):
        queued.append(effects)

    monkeypatch.setattr(transaction_cache, "_run", delay)
    await claim_cache_service.update_after_commit(db_session, 42, full=True)
    await db_session.commit()
    await claim_cache_service.update_after_commit(db_session, 42, full=False)
    await db_session.commit()
    await run(queued[1])
    await run(queued[0])
    assert not await claim_cache_service.is_full(42)
    assert redis_client.key("order", "claim_full", 42) not in cache_redis.values


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="requires explicit dedicated test Redis URL")
async def test_real_redis_lua_full_generation_and_cancellation(db_session, monkeypatch):
    from redis.asyncio import Redis

    client = Redis.from_url(os.environ["TEST_REDIS_URL"], decode_responses=True)
    monkeypatch.setattr(settings, "REDIS_KEY_PREFIX", f"cacheclaims:{uuid4().hex}:")
    monkeypatch.setattr(redis_client, "get_redis", lambda: client)
    keys = [redis_client.key("order", "claim_full", 42), redis_client.key("order", "claim_generation", 42)]
    try:
        await claim_cache_service.update_after_commit(db_session, 42, full=True)
        await db_session.commit()
        assert await claim_cache_service.is_full(42)
        await claim_cache_service.update_after_commit(db_session, 42, full=False)
        await db_session.commit()
        assert not await claim_cache_service.is_full(42)
        assert await client.get(keys[0]) is None
    finally:
        await client.delete(*keys)
        await client.aclose()


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="requires explicit dedicated test Redis URL")
@pytest.mark.parametrize("reset_all_keys", [False, True], ids=["generation-eviction", "redis-state-reset"])
async def test_redis_generation_reset_cannot_replay_old_full_callback(db_session, monkeypatch, reset_all_keys):
    from redis.asyncio import Redis

    client = Redis.from_url(os.environ["TEST_REDIS_URL"], decode_responses=True)
    monkeypatch.setattr(settings, "REDIS_KEY_PREFIX", f"cacheclaims-reset:{uuid4().hex}:")
    monkeypatch.setattr(redis_client, "get_redis", lambda: client)
    keys = [redis_client.key("order", "claim_full", 42), redis_client.key("order", "claim_generation", 42)]
    queued = []
    run = transaction_cache._run

    async def delay(effects):
        queued.append(effects)

    monkeypatch.setattr(transaction_cache, "_run", delay)
    try:
        await claim_cache_service.update_after_commit(db_session, 42, full=True)
        await db_session.commit()
        old_generation = await client.get(keys[1])
        # Delete just the generation key to model volatile-lru eviction; the
        # second case models loss of all state on Redis restart.
        await client.delete(*(keys if reset_all_keys else [keys[1]]))
        await claim_cache_service.update_after_commit(db_session, 42, full=False)
        await db_session.commit()
        new_generation = await client.get(keys[1])
        await run(queued[1])
        assert not await claim_cache_service.is_full(42)
        await run(queued[0])
        assert not await claim_cache_service.is_full(42)
        assert await client.get(keys[0]) is None
        assert old_generation != new_generation
        assert await client.get(keys[1]) == new_generation
    finally:
        await client.delete(*keys)
        await client.aclose()


def test_synchronous_session_without_event_loop_does_not_raise():
    session = Session()

    async def effect():
        raise AssertionError("a synchronous caller cannot await")

    session.info[transaction_cache._EFFECTS] = {"sync": [(None, effect)]}
    transaction_cache._committed(session)
    assert not session.info
