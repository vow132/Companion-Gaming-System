"""Periodic restore checks in a separate container without an HTTP application."""

import asyncio
import logging

from prometheus_client import start_http_server
from app.core.config import settings

logger = logging.getLogger(__name__)


async def _restore_verify_loop() -> None:
    """定期备份恢复演练：失败计入 background_job_runs_total{result="error"} 并触发告警。"""
    import os
    import tempfile
    from pathlib import Path as _Path

    from app.core.singleton import run_exclusive

    interval_hours = settings.BACKUP_RESTORE_VERIFY_INTERVAL_HOURS
    if interval_hours <= 0:
        await asyncio.Event().wait()
    if not os.environ.get("MYSQL_ROOT_PASSWORD"):
        raise RuntimeError("恢复演练缺少数据库凭证")

    async def _verify() -> None:
        from scripts.verify_backup_restore import _download_latest, verify

        with tempfile.TemporaryDirectory() as workdir:
            dump = _Path(workdir) / "latest.sql.gz"
            try:
                label = await _download_latest(dump)
            except RuntimeError as exc:
                # 还没有任何成功备份 / COS 未配置：不算演练失败
                logger.info("Backup restore drill skipped: %s", exc)
                return
            problems = await verify(dump)
        if problems:
            raise RuntimeError(f"备份恢复演练失败 {label}: {problems}")
        logger.info("Backup restore drill passed: %s", label)

    while True:
        await asyncio.sleep(interval_hours * 3600)
        try:
            await run_exclusive("backup_restore_verify", _verify, metric="backup_restore_verify")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Backup restore drill failed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    start_http_server(9101)
    asyncio.run(_restore_verify_loop())
