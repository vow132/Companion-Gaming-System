"""Batched cleanup of expired new-order broadcast notifications.

Publishing an order writes one broadcast notification per active non-admin
user, so the table grows by hundreds of thousands of rows per day. Left
unbounded it slows every insert and every read on that table. Only the
new-order broadcasts are pruned: other notification types and system
announcements are kept. Deletion happens in small transactions so a single
cleanup never holds a long-running lock.
"""

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 每批删除提交后主动让路的时间（秒）。见函数内注释。
_BATCH_YIELD_SECONDS = 0.15


async def cleanup_expired_notifications(
    session: AsyncSession,
    *,
    retention_days: int,
    batch_size: int = 2000,
) -> int:
    """Delete notifications older than ``retention_days`` in bounded batches.

    Returns the total number of deleted rows. Each batch commits on its own so
    the lock is released between batches; the loop stops as soon as a batch
    deletes fewer rows than requested (i.e. nothing left to remove).
    """
    if retention_days <= 0:
        return 0

    batch_size = max(1, min(int(batch_size), 50_000))
    # 为什么小批次 + 批间让路：生产一次清理曾删 8.9 万~120 万行，单条大 DELETE
    # 长时间持锁并占满 IO，期间的发单插入从 1 秒退化到 6~15 秒。改成每批最多
    # batch_size 行、提交后 sleep 0.15 秒，把锁和 IO 切成短片段，让发单插入在
    # 批次之间有机会执行；循环到某批删不满 batch_size 即说明已清空。
    #
    # 为什么保留 link 过滤：SYSTEM_ANNOUNCEMENT 里既有「新订单发布」广播，也有
    # 管理员发的真正系统公告。只有 link 指向 /orders/ 的才是可清理的广播，漏掉
    # 这个过滤会把真正的系统公告一起删掉。
    #
    # 索引：type 等值 + created_at 范围可走 ix_notifications_type_created；
    # link LIKE 只作为回表后的行过滤，created_at 不套函数，避免退化为全表扫描。
    # retention_days/batch_size 是服务端控制的整数，绝不来自用户输入。
    statement = text(
        f"DELETE FROM notifications "
        f"WHERE type='SYSTEM_ANNOUNCEMENT' "
        f"AND created_at < DATE_SUB(NOW(), INTERVAL {int(retention_days)} DAY) "
        f"AND link LIKE '/orders/%' "
        f"LIMIT {batch_size}"
    )

    deleted_total = 0
    while True:
        result = await session.execute(statement)
        await session.commit()
        deleted = result.rowcount or 0
        deleted_total += deleted
        if deleted < batch_size:
            break
        await asyncio.sleep(_BATCH_YIELD_SECONDS)

    # 公开新单广播（一单一行）同样按保留期清理；已读记录随外键级联删除。
    broadcast_statement = text(
        "DELETE FROM order_broadcasts "
        f"WHERE created_at < DATE_SUB(UTC_TIMESTAMP(), INTERVAL {int(retention_days)} DAY) "
        f"LIMIT {batch_size}"
    )
    while True:
        result = await session.execute(broadcast_statement)
        await session.commit()
        deleted = result.rowcount or 0
        deleted_total += deleted
        if deleted < batch_size:
            break
        await asyncio.sleep(_BATCH_YIELD_SECONDS)

    if deleted_total:
        logger.info(
            "Notification cleanup removed %s rows older than %s days",
            deleted_total,
            retention_days,
        )
    return deleted_total


async def cleanup_stale_user_sessions(
    session: AsyncSession,
    *,
    retention_days: int,
    batch_size: int = 2000,
) -> int:
    """删除已撤销或已过期超过 ``retention_days`` 天的登录会话行。

    每次登录都会插入一行，之前从不清理，表会随用户量线性无限增长。仍有效
    的会话（未撤销且未过期）永远不会被删。
    """
    if retention_days <= 0:
        return 0
    batch_size = max(1, min(int(batch_size), 50_000))
    statement = text(
        "DELETE FROM user_sessions "
        "WHERE (revoked_at IS NOT NULL AND revoked_at < DATE_SUB(UTC_TIMESTAMP(), "
        f"INTERVAL {int(retention_days)} DAY)) "
        "OR expires_at < DATE_SUB(UTC_TIMESTAMP(), "
        f"INTERVAL {int(retention_days)} DAY) "
        f"LIMIT {batch_size}"
    )
    deleted_total = 0
    while True:
        result = await session.execute(statement)
        await session.commit()
        deleted = result.rowcount or 0
        deleted_total += deleted
        if deleted < batch_size:
            break
        await asyncio.sleep(_BATCH_YIELD_SECONDS)
    if deleted_total:
        logger.info(
            "Session cleanup removed %s stale rows older than %s days",
            deleted_total,
            retention_days,
        )
    return deleted_total


async def cleanup_old_notifications(
    session: AsyncSession,
    *,
    read_retention_days: int,
    max_retention_days: int,
    batch_size: int = 2000,
) -> int:
    """普通通知保留策略：已读的保留 ``read_retention_days`` 天，任何通知最多保留
    ``max_retention_days`` 天。

    通知只是提醒，业务事实都在订单/钱包/售后表里；不设上限的话，这张表会随
    用户量和时间线性增长，拖慢未读数和列表查询。聊天消息不在这里清理：它们
    是售后与纠纷的证据，单独长期保存。
    """
    total = 0
    statements = []
    if read_retention_days > 0:
        statements.append(
            "DELETE FROM notifications WHERE is_read = 1 AND created_at < "
            f"DATE_SUB(UTC_TIMESTAMP(), INTERVAL {int(read_retention_days)} DAY) "
            "LIMIT {batch}"
        )
    if max_retention_days > 0:
        statements.append(
            "DELETE FROM notifications WHERE created_at < "
            f"DATE_SUB(UTC_TIMESTAMP(), INTERVAL {int(max_retention_days)} DAY) "
            "LIMIT {batch}"
        )
    batch_size = max(1, min(int(batch_size), 50_000))
    for template in statements:
        statement = text(template.format(batch=batch_size))
        while True:
            result = await session.execute(statement)
            await session.commit()
            deleted = result.rowcount or 0
            total += deleted
            if deleted < batch_size:
                break
            await asyncio.sleep(_BATCH_YIELD_SECONDS)
    if total:
        logger.info("Notification retention removed %s rows", total)
    return total
