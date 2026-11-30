"""Periodic restore checks in a separate container without an HTTP application."""

import asyncio
import logging
import tempfile
from pathlib import Path

from prometheus_client import Gauge, start_http_server
from app.core.config import settings

logger = logging.getLogger(__name__)
LAST_SUCCESS = Gauge("backup_restore_last_success_timestamp_seconds", "Last successful restore verification")


async def _verify_latest() -> None:
    from scripts.verify_backup_restore import _download_latest, verify

    with tempfile.TemporaryDirectory() as workdir:
        dump = Path(workdir) / "latest.sql.gz"
        label = await _download_latest(dump)
        problems = await verify(dump)
    if problems:
        raise RuntimeError(f"备份恢复演练失败 {label}: {problems}")
    LAST_SUCCESS.set_to_current_time()
    logger.info("Backup restore drill passed: %s", label)


async def _restore_verify_loop() -> None:
    """定期备份恢复演练：失败计入 background_job_runs_total{result="error"} 并触发告警。"""
    from app.core.singleton import run_exclusive

    interval_hours = settings.BACKUP_RESTORE_VERIFY_INTERVAL_HOURS
    if interval_hours <= 0:
        await asyncio.Event().wait()

    while True:
        await asyncio.sleep(interval_hours * 3600)
        try:
            await run_exclusive("backup_restore_verify", _verify_latest, metric="backup_restore_verify")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Backup restore drill failed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    start_http_server(9101)
    asyncio.run(_restore_verify_loop())
