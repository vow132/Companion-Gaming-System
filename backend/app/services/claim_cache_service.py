"""Redis full-order hint; MySQL remains the final claim authority."""

import asyncio
import logging
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core import redis_client
from app.core.transaction_cache import after_commit

logger = logging.getLogger(__name__)
FULL_TTL_SECONDS = 600
_NEW_GENERATION = "redis.call('set', KEYS[1], ARGV[1], 'EX', ARGV[2]); return ARGV[1]"
_IS_FULL = "local v = redis.call('get', KEYS[1]); if v and v == redis.call('get', KEYS[2]) then return 1 else return 0 end"
_UPDATE = """
if redis.call('get', KEYS[2]) ~= ARGV[1] then return 0 end
if ARGV[2] == '1' then
    redis.call('set', KEYS[1], ARGV[1], 'EX', ARGV[3])
else
    redis.call('del', KEYS[1])
end
return 1
"""


async def is_full(order_id: int) -> bool:
    client = redis_client.get_redis()
    if client is None:
        return False
    try:
        return bool(await asyncio.wait_for(client.eval(
            _IS_FULL, 2, redis_client.key("order", "claim_full", order_id),
            redis_client.key("order", "claim_generation", order_id),
        ), 0.5))
    except Exception:
        logger.warning("Redis claim precheck unavailable; using MySQL", exc_info=True)
        return False


_ADMISSION = """
local now = redis.call('TIME')
local millis = tonumber(now[1]) * 1000 + math.floor(tonumber(now[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', millis)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], millis + tonumber(ARGV[3]), ARGV[1])
redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[3]))
return 1
"""
_ADMISSION_TASKS: set[asyncio.Task] = set()


async def acquire_admission(order_id: int, max_claims: int) -> tuple[bool, str | None]:
    """Bound in-flight funding transactions; Redis cannot reserve a DB claim."""
    client = redis_client.get_redis()
    if client is None:
        return True, None
    token = uuid4().hex
    try:
        allowed = await asyncio.wait_for(client.eval(
            _ADMISSION, 1, redis_client.key("order", "claim_admission", order_id),
            token, max(1, max_claims) * 3, 60_000,
        ), 0.5)
        return bool(allowed), token if allowed else None
    except Exception:
        logger.warning("Redis claim admission unavailable; using MySQL", exc_info=True)
        return True, None


async def release_admission(order_id: int, token: str | None) -> None:
    client = redis_client.get_redis()
    if client is None or token is None:
        return
    try:
        await asyncio.wait_for(client.zrem(redis_client.key("order", "claim_admission", order_id), token), 0.5)
    except Exception:
        logger.warning("Claim admission lease will expire", exc_info=True)


def track_admission(db: AsyncSession, order_id: int, token: str | None) -> None:
    if token is not None:
        db.info.setdefault("claim_admission_leases", []).append((order_id, token))


@event.listens_for(Session, "after_transaction_end")
def _release_transaction_admission(session: Session, transaction) -> None:
    # Flush/savepoint completion cannot reopen the gate while funding locks
    # remain held. Outer commit, rollback and close all release the lease.
    if transaction.parent is not None:
        return
    leases = session.info.pop("claim_admission_leases", [])
    if not leases:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.debug("No running event loop for %s claim admission leases; relying on expiry", len(leases))
        return
    for order_id, token in leases:
        task = loop.create_task(release_admission(order_id, token))
        _ADMISSION_TASKS.add(task)
        task.add_done_callback(_ADMISSION_TASKS.discard)


async def update_after_commit(db: AsyncSession, order_id: int, *, full: bool) -> None:
    client = redis_client.get_redis()
    if client is None:
        return
    # Order mutations already hold MySQL funding locks. Replace the generation
    # in that order; unique tokens cannot repeat after Redis eviction/restart,
    # so an older callback cannot overwrite a newer cancellation. Rollbacks
    # may cause a harmless cache miss.
    generation_key = redis_client.key("order", "claim_generation", order_id)
    generation = uuid4().hex
    try:
        await asyncio.wait_for(client.eval(
            _NEW_GENERATION, 1, generation_key, generation, FULL_TTL_SECONDS * 2,
        ), 0.5)
    except Exception:
        logger.warning("Redis claim generation unavailable; keeping MySQL authority", exc_info=True)
        return

    async def update() -> None:
        current_client = redis_client.get_redis()
        if current_client is None:
            return
        key = redis_client.key("order", "claim_full", order_id)
        await current_client.eval(_UPDATE, 2, key, generation_key, str(generation), "1" if full else "0", FULL_TTL_SECONDS)

    after_commit(db, f"claim_full:{order_id}", update)
