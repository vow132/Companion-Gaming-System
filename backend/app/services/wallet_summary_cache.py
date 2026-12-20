"""Version-checked Redis wallet summaries; no uncommitted value is cached."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import redis_client
from app.core.transaction_cache import DIRTY_WALLETS, after_commit
from app.models.wallet import WalletTransaction, WalletTransactionType

logger = logging.getLogger(__name__)
TTL_SECONDS = 120
SUMMARY_TYPES = frozenset((
    WalletTransactionType.RECHARGE,
    WalletTransactionType.RECHARGE_REVERSAL,
    WalletTransactionType.ORDER_PAYMENT,
    WalletTransactionType.SERVICE_FEE_SETTLE,
    WalletTransactionType.TIP_PAYMENT,
    WalletTransactionType.COUPON_SUBSIDY,
    WalletTransactionType.COUPON_SUBSIDY_REVERSAL,
    WalletTransactionType.AFTERSALE_REFUND,
))


def invalidate_after_commit(db: AsyncSession, wallet_id: int) -> None:
    db.info.setdefault(DIRTY_WALLETS, set()).add(wallet_id)

    async def invalidate() -> None:
        client = redis_client.get_redis()
        if client is not None:
            await client.delete(redis_client.key("wallet", "spending_summary", wallet_id))

    after_commit(db, f"wallet_summary:{wallet_id}", invalidate)


async def get_summary(
    db: AsyncSession,
    wallet_id: int,
    compute: Callable[[], Awaitable[tuple[Decimal, Decimal]]],
) -> tuple[Decimal, Decimal]:
    client = redis_client.get_redis()
    if client is None or wallet_id in db.info.get(DIRTY_WALLETS, set()):
        return await compute()
    # This indexed last-row lookup is much cheaper than scanning the ledger.
    # It also rejects an old cache value if invalidation was lost, or a reader
    # finished its aggregate before a concurrent writer committed.
    version = await db.scalar(select(WalletTransaction.id).where(
        WalletTransaction.wallet_id == wallet_id,
    ).order_by(WalletTransaction.id.desc()).limit(1)) or 0
    key = redis_client.key("wallet", "spending_summary", wallet_id)
    try:
        raw = await asyncio.wait_for(client.get(key), 0.5)
        if raw is not None:
            cached = json.loads(raw)
            if cached["version"] == version:
                return Decimal(cached["recharged"]), Decimal(cached["spent"])
    except Exception:
        logger.warning("Redis wallet summary unavailable; computing from ledger", exc_info=True)
        return await compute()
    summary = await compute()
    try:
        await asyncio.wait_for(client.set(key, json.dumps({
            "version": version,
            "recharged": str(summary[0]),
            "spent": str(summary[1]),
        }), ex=TTL_SECONDS), 0.5)
    except Exception:
        logger.warning("Redis wallet summary cache write failed", exc_info=True)
    return summary
