"""Periodic jobs shared by the embedded compatibility mode and scheduler worker."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.core.config import settings

logger = logging.getLogger(__name__)

# 到账时效自动结算后台任务（优雅关闭时 cancel）
PAYOUT_SCAN_INTERVAL_SECONDS = 600  # 每 10 分钟扫描一次

# 过期通知清理任务（保留期由 settings.NOTIFICATION_RETENTION_DAYS 控制）

# 充值订单主动查询补单（回调丢失时兜底）
RECHARGE_SYNC_INTERVAL_SECONDS = 600  # 每 10 分钟扫描一次待支付订单

# 数据库容灾备份调度：每 15 秒检查一次是否到点/有手动请求。
DB_BACKUP_POLL_SECONDS = 15


async def _scan_operational_alerts_once(*, kinds=None) -> None:
    from app.db import session as session_module
    from app.services.operational_alert_service import scan_operational_alerts

    async with session_module.async_session_factory() as session:
        async with session.begin():
            if kinds == {"USER_RISK"} and session_module.read_session_factory is not None:
                async with session_module.read_session_factory() as reader:
                    await scan_operational_alerts(session, kinds=kinds, metrics_db=reader)
            else:
                await scan_operational_alerts(session, kinds=kinds)


async def _operational_alert_loop() -> None:
    """每分钟检查无人接单；用户异常率由独立慢周期任务聚合。"""
    from app.core.singleton import run_exclusive

    while True:
        try:

            async def scan():
                await _scan_operational_alerts_once(kinds={"UNCLAIMED"})

            await run_exclusive("operational_alerts", scan, metric="operational_alerts")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Operational alert scan failed; will retry")
        await asyncio.sleep(60)


async def _risk_metrics_loop() -> None:
    """Aggregate the unchanged 30-day risk metrics on a separate slow cadence."""
    from app.core.singleton import run_exclusive

    async def scan():
        await _scan_operational_alerts_once(kinds={"USER_RISK"})

    while True:
        try:
            await run_exclusive("risk_metrics", scan, metric="risk_metrics")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Risk metrics scan failed; will retry")
        await asyncio.sleep(settings.RISK_METRICS_SCAN_INTERVAL_SECONDS)


async def _staging_cleanup_loop() -> None:
    from app.core.singleton import run_exclusive
    from app.db.session import async_session_factory
    from app.services.direct_upload_service import cleanup_staging

    async def cleanup():
        async with async_session_factory() as session:
            await cleanup_staging(session)

    while True:
        try:
            await run_exclusive("staging_cleanup", cleanup, metric="staging_cleanup")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Staging cleanup failed; will retry")
        await asyncio.sleep(60)


async def _db_backup_loop() -> None:
    """在全局锁内定期回收超时记录并调度到期备份。"""
    from app.core.singleton import run_exclusive
    from app.services.db_backup_service import recover_stale_runs, run_if_due

    async def _locked_run() -> None:
        recovered = await recover_stale_runs()
        if recovered:
            logger.warning("Recovered %s stale database backup run(s)", recovered)
        await run_if_due()

    while True:
        try:
            await run_exclusive("db_backup", _locked_run, metric="db_backup_tick")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Database backup scheduler run failed")
        await asyncio.sleep(DB_BACKUP_POLL_SECONDS)


async def _payout_scan_loop() -> None:
    """周期扫描到账时效到期的交付名额并自动结算。

    逐条 try/except：单次扫描失败只 log，等待下一轮；取消时立即退出。
    """
    from app.core.singleton import run_exclusive
    from app.services.payout_scheduler import scan_due_payouts_batched

    while True:
        await asyncio.sleep(PAYOUT_SCAN_INTERVAL_SECONDS)
        try:
            _ran, settled_ids = await run_exclusive("payout_scan", scan_due_payouts_batched, metric="payout_scan")
            if settled_ids:
                logger.info("Payout delay scheduler settled %s claims", len(settled_ids))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Payout delay scheduler scan failed")


async def _notification_cleanup_loop() -> None:
    """周期清理过期通知、共享新单广播与会话，避免历史记录无限增长。

    分批删除 + 每批独立提交，避免一次清理长时间持锁；单批失败只记日志，
    等下一轮重试。
    """
    from app.core.singleton import run_exclusive
    from app.db.session import async_session_factory
    from app.services.email_code_service import cleanup_old_codes
    from app.services.notification_cleanup import (
        cleanup_expired_notifications,
        cleanup_old_notifications,
        cleanup_stale_user_sessions,
    )

    async def _cleanup() -> None:
        async with async_session_factory() as session:
            await cleanup_expired_notifications(
                session,
                retention_days=settings.NOTIFICATION_RETENTION_DAYS,
                batch_size=settings.NOTIFICATION_CLEANUP_BATCH_SIZE,
            )
        async with async_session_factory() as session:
            await cleanup_old_notifications(
                session,
                read_retention_days=settings.NOTIFICATION_READ_RETENTION_DAYS,
                max_retention_days=settings.NOTIFICATION_MAX_RETENTION_DAYS,
                batch_size=settings.NOTIFICATION_CLEANUP_BATCH_SIZE,
            )
        async with async_session_factory() as session:
            await cleanup_stale_user_sessions(
                session,
                retention_days=settings.USER_SESSION_RETENTION_DAYS,
                batch_size=settings.NOTIFICATION_CLEANUP_BATCH_SIZE,
            )
        async with async_session_factory() as session:
            await cleanup_old_codes(session, batch_size=settings.NOTIFICATION_CLEANUP_BATCH_SIZE)

    while True:
        await asyncio.sleep(settings.NOTIFICATION_CLEANUP_INTERVAL_SECONDS)
        try:
            await run_exclusive("notification_cleanup", _cleanup, metric="notification_cleanup")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Notification cleanup scan failed")


async def _recharge_sync_loop() -> None:
    """周期查询上游支付状态，给「用户已付款但回调没到」的充值单补单。

    单轮失败只 log，等待下一轮；取消时立即退出。补单入账由
    ``sync_pending_recharges`` 内部按金额核对后调用 ``complete_recharge``
    完成，本身就幂等，因此这里每轮全量扫一遍是安全的。
    """
    from app.core.singleton import run_exclusive
    from app.db.session import async_session_factory
    from app.services.recharge_query_service import sync_pending_recharges

    async def _sync() -> dict:
        async with async_session_factory() as session:
            result = await sync_pending_recharges(session)
            await session.commit()
            return result

    while True:
        await asyncio.sleep(RECHARGE_SYNC_INTERVAL_SECONDS)
        try:
            _ran, summary = await run_exclusive("recharge_sync", _sync, metric="recharge_sync")
            summary = summary or {}
            if summary.get("paid"):
                logger.info(
                    "Recharge sync recovered %s of %s pending orders: %s",
                    summary["paid"],
                    summary["scanned"],
                    summary,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Recharge sync scan failed")


async def _admin_exports_loop() -> None:
    from app.core.singleton import run_exclusive
    from app.services.admin_export_service import process_export_jobs

    while True:
        try:
            await run_exclusive("admin_exports", process_export_jobs, metric="admin_exports")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Admin export worker failed; will retry")
        await asyncio.sleep(30)


async def _history_archive_loop() -> None:
    from app.core.singleton import run_exclusive
    from app.services.history_archive_service import archive_history_once

    while True:
        try:
            await run_exclusive("history_archive", archive_history_once, metric="history_archive")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("History archive copy failed; will retry")
        await asyncio.sleep(3600)


def start_background_tasks(*, enabled: bool = True) -> list[asyncio.Task]:
    if not enabled:
        logger.info("Embedded background tasks disabled")
        return []
    jobs: tuple[tuple[str, Callable[[], Awaitable[None]]], ...] = (
        ("payout_scan", _payout_scan_loop),
        ("notification_cleanup", _notification_cleanup_loop),
        ("recharge_sync", _recharge_sync_loop),
        ("db_backup", _db_backup_loop),
        ("staging_cleanup", _staging_cleanup_loop),
        ("operational_alerts", _operational_alert_loop),
        ("risk_metrics", _risk_metrics_loop),
        ("admin_exports", _admin_exports_loop),
    )
    if settings.HISTORY_ARCHIVE_ENABLED:
        jobs += (("history_archive", _history_archive_loop),)
    tasks = [asyncio.create_task(job(), name=f"scheduler:{name}") for name, job in jobs]
    logger.info(
        "Started %s background jobs (risk metrics interval=%ss)",
        len(tasks),
        settings.RISK_METRICS_SCAN_INTERVAL_SECONDS,
    )
    return tasks


async def stop_background_tasks(tasks: list[asyncio.Task]) -> None:
    # Cancel every job before awaiting any one of them; locks release in finally.
    for task in tasks:
        task.cancel()
    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for task, result in zip(tasks, results):
            if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                logger.error("Background job %s stopped with an error: %s", task.get_name(), result)
    tasks.clear()
