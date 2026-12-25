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
from datetime import datetime, timedelta, timezone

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
    """分批删除超过保留期的新单广播通知，返回总删除行数。

    每批独立提交释放锁；某批删除不足 batch_size 行时结束该表清理。
    其他通知类型和真正的系统公告不在此清理。
    """
    if retention_days <= 0:
        return 0

    batch_size = max(1, min(int(batch_size), 50_000))
    # 固定 naive UTC 截止时间，不依赖数据库会话时区。
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=int(retention_days)
    )
    parameters = {
        "cutoff": cutoff,
        "batch_size": batch_size,
    }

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
    # 即使参数由服务端控制，也统一绑定，避免 SQL 拼接及数据库方言时间函数。
    statement = text(
        "DELETE FROM notifications "
        "WHERE type='SYSTEM_ANNOUNCEMENT' "
        "AND created_at < :cutoff "
        "AND link LIKE '/orders/%' "
        "LIMIT :batch_size"
    )

    deleted_total = 0
    while True:
        result = await session.execute(statement, parameters)
        await session.commit()
        deleted = result.rowcount or 0
        deleted_total += deleted
        if deleted < batch_size:
            break
        await asyncio.sleep(_BATCH_YIELD_SECONDS)

    # 公开新单广播（一单一行）同样按保留期清理；已读记录随外键级联删除。
    broadcast_statement = text(
        "DELETE FROM order_broadcasts "
        "WHERE created_at < :cutoff "
        "LIMIT :batch_size"
    )
    while True:
        result = await session.execute(broadcast_statement, parameters)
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
    # 两个条件共用同一 naive UTC 截止时间，避免批次间时间边界漂移。
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=int(retention_days)
    )
    parameters = {
        "cutoff": cutoff,
        "batch_size": batch_size,
    }
    statement = text(
        "DELETE FROM user_sessions "
        "WHERE (revoked_at IS NOT NULL AND revoked_at < :cutoff) "
        "OR expires_at < :cutoff "
        "LIMIT :batch_size"
    )

    deleted_total = 0
    while True:
        result = await session.execute(statement, parameters)
        # 每批释放锁；满批后主动让路，避免长事务占用锁和 IO。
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
    if read_retention_days <= 0 and max_retention_days <= 0:
        return 0

    batch_size = max(1, min(int(batch_size), 50_000))
    # 两个策略基于同一 naive UTC 当前时间；截止时间和批大小均绑定。
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    statements = []

    if read_retention_days > 0:
        cutoff = now - timedelta(days=int(read_retention_days))
        statements.append(
            (
                text(
                    "DELETE FROM notifications "
                    "WHERE is_read = 1 AND created_at < :cutoff "
                    "LIMIT :batch_size"
                ),
                {
                    "cutoff": cutoff,
                    "batch_size": batch_size,
                },
            )
        )

    if max_retention_days > 0:
        cutoff = now - timedelta(days=int(max_retention_days))
        statements.append(
            (
                text(
                    "DELETE FROM notifications "
                    "WHERE created_at < :cutoff "
                    "LIMIT :batch_size"
                ),
                {
                    "cutoff": cutoff,
                    "batch_size": batch_size,
                },
            )
        )

    total = 0
    for statement, parameters in statements:
        while True:
            result = await session.execute(statement, parameters)
            # 分批提交释放锁，满批后让路，避免普通通知清理拖慢业务写入。
            await session.commit()
            deleted = result.rowcount or 0
            total += deleted
            if deleted < batch_size:
                break
            await asyncio.sleep(_BATCH_YIELD_SECONDS)

    if total:
        logger.info("Notification retention removed %s rows", total)
    return total
