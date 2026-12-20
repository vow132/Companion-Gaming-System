"""Redis full-order hint; MySQL remains the final claim authority."""

import asyncio
import logging
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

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
