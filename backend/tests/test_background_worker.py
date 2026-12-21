"""Background isolation, independent risk cadence and scheduler lock cleanup."""

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.order import Order, OrderStatus
from app.models.risk_alert import RiskAlert
from app.models.user import User
from app.services import background_tasks, operational_alert_service
from app.services.operational_alert_service import get_settings, scan_operational_alerts


def test_scheduler_restarts_do_not_count_old_multiprocess_files(tmp_path):
    old = tmp_path / "counter_999999.db"
    old.write_bytes(b"previous scheduler process")
    code = (
        "from scripts.scheduler_worker import configure_single_process_metrics; "
        "configure_single_process_metrics(); "
        "from app.core.metrics import render; "
        "from prometheus_client import Counter; "
        "Counter('scheduler_restart_probe', 'restart probe').inc(); "
        "print(next(line for line in render()[0].decode().splitlines() "
        "if line.startswith('scheduler_restart_probe_total ')))"
    )
    env = {
        **os.environ,
        "PROMETHEUS_MULTIPROC_DIR": str(tmp_path),
        "prometheus_multiproc_dir": str(tmp_path),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for _ in range(2):
        result = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        assert result.stdout.strip() == "scheduler_restart_probe_total 1.0"
    assert list(tmp_path.glob("*.db")) == [old]


def test_scheduler_metrics_keep_token_required_and_export_job_counts(monkeypatch):
    from scripts.scheduler_worker import metrics_response

    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    assert metrics_response("/metrics", "")[0] == 403
    monkeypatch.setattr(settings, "METRICS_TOKEN", "scheduler-metrics-test-token")
    assert metrics_response("/metrics", "Bearer wrong-token")[0] == 403
    assert metrics_response("/health", "Bearer scheduler-metrics-test-token")[0] == 404
    code, body, content_type = metrics_response("/metrics", "Bearer scheduler-metrics-test-token")
    assert code == 200 and b"background_job_runs_total" in body
    assert content_type.startswith("text/plain")


async def test_web_lifespan_disables_all_periodic_jobs_and_cleans_up_on_error(monkeypatch):
    from importlib import import_module

    from app import main
    from app.core import redis_client, singleton

    connection_manager = import_module("app.services.connection_manager")

    monkeypatch.setattr(settings, "ENABLE_BACKGROUND_TASKS", False)
    monkeypatch.setattr(main, "_check_deployment_config", lambda: None)
    monkeypatch.setattr(main, "init_db", AsyncMock())
    close_db = AsyncMock()
    close_redis = AsyncMock()
    monkeypatch.setattr(main, "close_db", close_db)
    monkeypatch.setattr(redis_client, "close_redis", close_redis)
    monkeypatch.setattr(singleton, "run_exclusive", AsyncMock(return_value=(True, None)))
    manager = type("Manager", (), {"start": AsyncMock(), "stop": AsyncMock()})()
    monkeypatch.setattr(connection_manager, "get_connection_manager", lambda: manager)
    loops = []
    for name in (
        "_payout_scan_loop",
        "_notification_cleanup_loop",
        "_recharge_sync_loop",
        "_db_backup_loop",
        "_staging_cleanup_loop",
        "_operational_alert_loop",
        "_risk_metrics_loop",
        "_admin_exports_loop",
    ):
        loop = AsyncMock()
        loops.append(loop)
        monkeypatch.setattr(background_tasks, name, loop)
    with pytest.raises(RuntimeError, match="body failed"):
        async with main.lifespan(main.app):
            raise RuntimeError("body failed")
    assert all(loop.await_count == 0 for loop in loops)
    manager.start.assert_awaited_once()
    manager.stop.assert_awaited_once()
    close_redis.assert_awaited_once()
    close_db.assert_awaited_once()


async def test_embedded_compatibility_starts_and_cancels_each_job(monkeypatch):
    cancelled = []

    async def job():
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(asyncio.current_task().get_name())

    for name in (
        "_payout_scan_loop",
        "_notification_cleanup_loop",
        "_recharge_sync_loop",
        "_db_backup_loop",
        "_staging_cleanup_loop",
        "_operational_alert_loop",
        "_risk_metrics_loop",
        "_admin_exports_loop",
    ):
        monkeypatch.setattr(background_tasks, name, job)
    tasks = background_tasks.start_background_tasks()
    assert len(tasks) == 8
    await asyncio.sleep(0)
    await background_tasks.stop_background_tasks(tasks)
    assert tasks == []
    assert len(cancelled) == 8


async def test_light_and_heavy_scans_use_independent_locks_and_intervals(monkeypatch):
    from app.core import singleton

    scans, locks, sleeps = [], [], []

    async def scan(*, kinds):
        scans.append(kinds)

    async def exclusive(name, job, **kwargs):
        locks.append(name)
        return True, await job()

    async def one_tick(seconds):
        sleeps.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr(background_tasks, "_scan_operational_alerts_once", scan)
    monkeypatch.setattr(singleton, "run_exclusive", exclusive)
    monkeypatch.setattr(settings, "RISK_METRICS_SCAN_INTERVAL_SECONDS", 600)
    monkeypatch.setattr(background_tasks.asyncio, "sleep", one_tick)
    for loop in (background_tasks._operational_alert_loop, background_tasks._risk_metrics_loop):
        with pytest.raises(asyncio.CancelledError):
            await loop()
    assert scans == [{"UNCLAIMED"}, {"USER_RISK"}]
    assert locks == ["operational_alerts", "risk_metrics"]
    assert sleeps == [60, 600]


async def test_light_scan_keeps_active_user_risk_and_does_not_aggregate(db_session, monkeypatch):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    user = User(email="scheduler@example.com", username="scheduler", hashed_password="test")
    db_session.add(user)
    await db_session.flush()
    order = Order(
        user_id=user.id,
        game_name="test",
        current_rank="A",
        target_rank="B",
        price=10,
        created_at=now - timedelta(minutes=20),
    )
    risk = RiskAlert(
        dedup_key=f"USER_RISK:PUBLISHER:{user.id}",
        kind="USER_RISK",
        subject_id=user.id,
        subject_role="PUBLISHER",
        title="risk",
        snapshot={},
        status="OPEN",
        is_active=True,
        episode=1,
        first_triggered_at=now,
        last_triggered_at=now,
    )
    db_session.add_all([order, risk])
    await db_session.commit()
    collect = AsyncMock(side_effect=AssertionError("light scan aggregated user metrics"))
    monkeypatch.setattr(operational_alert_service, "collect_user_metrics", collect)
    result = await scan_operational_alerts(db_session, now=now, kinds={"UNCLAIMED"})
    await db_session.commit()
    assert result["created"] == 1 and result["checked_subjects"] == 0
    await db_session.refresh(risk)
    assert risk.is_active and risk.status == "OPEN"
    collect.assert_not_awaited()


async def test_split_risk_scan_uses_replica_and_matches_original_metric_values(db_session):
    from tests.conftest import _session_factory

    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    user = User(email="risk-scheduler@example.com", username="risk-scheduler", hashed_password="test")
    db_session.add(user)
    await db_session.flush()
    for _ in range(10):
        db_session.add(
            Order(
                user_id=user.id,
                game_name="test",
                current_rank="A",
                target_rank="B",
                price=10,
                created_at=now - timedelta(days=1),
                status=OrderStatus.CANCELLED,
            )
        )
    await get_settings(db_session)
    await db_session.commit()
    setting = await get_settings(db_session)
    expected = await operational_alert_service.collect_user_metrics(db_session, setting, now=now)
    async with _session_factory() as reader:
        result = await scan_operational_alerts(db_session, now=now, kinds={"USER_RISK"}, metrics_db=reader)
    await db_session.commit()
    risk = await db_session.scalar(select(RiskAlert).where(RiskAlert.kind == "USER_RISK"))
    assert result["created"] == 1 and result["checked_subjects"] == 1
    assert risk.snapshot == expected[0]
    assert not await db_session.scalar(select(RiskAlert).where(RiskAlert.kind == "UNCLAIMED"))


async def test_scheduler_shutdown_releases_real_distributed_lock(db_session, monkeypatch, tmp_path):
    from scripts import scheduler_worker

    from app.core.singleton import run_exclusive

    acquired = asyncio.Event()
    stop = asyncio.Event()
    monkeypatch.setattr(scheduler_worker, "_check_deployment_config", lambda: None)
    monkeypatch.setattr(scheduler_worker, "init_db", AsyncMock())
    close_db, close_redis = AsyncMock(), AsyncMock()
    monkeypatch.setattr(scheduler_worker, "close_db", close_db)
    monkeypatch.setattr(scheduler_worker, "close_redis", close_redis)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))

    async def held_job():
        acquired.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(
        scheduler_worker,
        "start_background_tasks",
        lambda: [asyncio.create_task(run_exclusive("scheduler_shutdown_test", held_job))],
    )
    worker = asyncio.create_task(scheduler_worker.run_scheduler(stop))
    try:
        await asyncio.wait_for(acquired.wait(), 3)
        assert (await run_exclusive("scheduler_shutdown_test", AsyncMock()))[0] is False
        assert (tmp_path / ".scheduler-heartbeat").exists()
        stop.set()
        await asyncio.wait_for(worker, 3)
        assert (await run_exclusive("scheduler_shutdown_test", AsyncMock(return_value="ok"))) == (True, "ok")
        assert not (tmp_path / ".scheduler-heartbeat").exists()
        close_db.assert_awaited_once()
        close_redis.assert_awaited_once()
    finally:
        if not worker.done():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
