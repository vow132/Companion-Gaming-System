"""后台定时任务的全局单实例锁（MySQL ``GET_LOCK``）。

多 worker / 多副本部署时，每个进程都会启动自己的调度循环。资金类任务
（到期自动结算、充值补单）虽然在行锁层面幂等，但每个进程都全量扫描一遍
既浪费又放大锁竞争；数据库备份更不能并发跑。这里用 MySQL 命名锁让同一
时刻只有一个进程执行某个任务，不需要额外基础设施：持锁连接断开（进程
崩溃）时 MySQL 会自动释放锁。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy import text

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def run_exclusive(name: str, job: Callable[[], Awaitable[T]]) -> tuple[bool, T | None]:
    """尝试获取名为 ``name`` 的全局锁并执行 ``job``。

    返回 ``(ran, result)``：锁被其他进程持有时立即返回 ``(False, None)``，
    不等待。锁连接在 job 执行期间一直占用，job 自己使用独立会话。
    """
    from app.db.session import engine

    lock_name = f"gbp:{name}"[:64]
    async with engine.connect() as conn:
        acquired = (
            await conn.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": lock_name})
        ).scalar()
        # GET_LOCK 是会话级的，不需要事务；结束隐式事务避免长事务快照。
        await conn.commit()
        if acquired != 1:
            return False, None
        try:
            return True, await job()
        finally:
            try:
                await conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
                await conn.commit()
            except Exception:  # noqa: BLE001 - 连接断开时锁已随会话释放
                logger.warning("Failed to release singleton lock %s", lock_name, exc_info=True)
