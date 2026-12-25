"""Worker-level batch safety checks recover revocation without per-socket SQL."""

import asyncio
from datetime import UTC, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocket

from app.core import redis_client
from app.core.config import settings
from app.services.connection_manager import ConnectionManager

module = import_module("app.services.connection_manager")


def row(sid, **overrides):
    state = dict(
        sid=sid,
        user_id=7,
        expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1),
        revoked_at=None,
        is_active=True,
        token_version=1,
        role="USER",
    )
    state.update(overrides)
    return SimpleNamespace(**state)


def fake_database(monkeypatch, rows, calls, failure=None):
    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, statement):
            values = next(iter(statement.compile().params.values()))
            calls.append(list(values))
            if failure:
                if callable(failure):
                    await failure()
                else:
                    raise failure
            return [item for item in rows if item.sid in values]

    monkeypatch.setattr(module.db_session_module, "async_session_factory", Session)


async def test_empty_worker_does_not_open_database(monkeypatch):
    def no_sql():
        raise AssertionError("Empty workers must not query SQL")

    monkeypatch.setattr(module.db_session_module, "async_session_factory", no_sql)
    await ConnectionManager()._validate_socket_auth()


async def test_periodic_validation_uses_replica_but_revocation_reads_primary(monkeypatch):
    calls = []
    fake_database(monkeypatch, [row("sid")], calls)
    primary = module.db_session_module.async_session_factory
    readers = []

    def replica():
        readers.append(True)
        return primary()

    monkeypatch.setattr(module.db_session_module, "read_session_factory", replica)
    monkeypatch.setattr(redis_client, "get_redis", lambda: object())
    manager = ConnectionManager()
    manager._subscription_ready.set()
    snapshot = [(AsyncMock(spec=WebSocket), module.SocketAuthSnapshot(7, "sid", 1, "USER"))]
    assert not await manager._invalid_socket_auth(snapshot, periodic=True)
    assert len(readers) == 1
    assert not await manager._invalid_socket_auth(snapshot)
    assert len(readers) == 1


async def test_sql_count_tracks_distinct_sid_batches_not_socket_count(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_USER", 100)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_BATCH_SIZE", 2)
    calls = []
    fake_database(monkeypatch, [row(f"sid-{index}") for index in range(5)], calls)
    manager = ConnectionManager()
    for index in range(5):
        for _ in range(3):
            assert await manager.connect(7, AsyncMock(spec=WebSocket), f"sid-{index}", token_version=1, role="USER")
    await manager._validate_socket_auth()
    assert len(calls) == 3 and sum(map(len, calls)) == 5
    assert len(manager.connections[7]) == 15
    await manager.stop()


@pytest.mark.parametrize("state", ["missing", "revoked", "expired", "disabled", "version", "role"])
async def test_batch_closes_only_stale_snapshot_and_preserves_matching_new_connection(monkeypatch, state):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    current = row("old")
    if state == "revoked":
        current.revoked_at = datetime.now(UTC)
    elif state == "expired":
        current.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    elif state == "disabled":
        current.is_active = False
    elif state == "version":
        current.token_version = 2
    elif state == "role":
        current.role = "BOOSTER"
    fresh_sid = "old" if state in ("version", "role") else "new"
    fresh_row = current if fresh_sid == "old" else row("new")
    if state == "disabled":
        fresh_row.user_id = 8
    rows = [fresh_row] if state == "missing" else [current] if fresh_sid == "old" else [current, fresh_row]
    calls = []
    fake_database(monkeypatch, rows, calls)
    manager = ConnectionManager()
    old, fresh = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    await manager.connect(7, old, "old", token_version=1, role="USER")
    await manager.connect(
        fresh_row.user_id, fresh, fresh_sid, token_version=fresh_row.token_version, role=fresh_row.role
    )
    old_epoch = manager.auth_epoch(7)
    await manager._validate_socket_auth()
    await asyncio.gather(*manager._close_tasks)
    old.close.assert_awaited_once_with(code=4001, reason="session invalidated")
    fresh.close.assert_not_awaited()
    assert manager.connections[fresh_row.user_id] == [(fresh_sid, fresh)]
    assert manager.auth_epoch(7) != old_epoch
    await manager.stop()


@pytest.mark.parametrize("slow_operation", ["socket-close", "redis-cleanup"])
async def test_successful_sql_with_slow_invalid_socket_cleanup_preserves_healthy_user(monkeypatch, slow_operation):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_INTERVAL_SECONDS", 0.005)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(module, "_SEND_TIMEOUT_SECONDS", 0.03)
    calls = []
    fake_database(monkeypatch, [row("old", token_version=2), row("healthy", user_id=8)], calls)
    manager = ConnectionManager()
    old, healthy = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    await manager.connect(7, old, "old", token_version=1, role="USER")
    await manager.connect(8, healthy, "healthy", token_version=1, role="USER")
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def stalled(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    if slow_operation == "socket-close":
        old.close.side_effect = stalled
    else:
        manager._leases[old] = (7, "old-lease", 0)

        async def stalled_cleanup(leases):
            if leases:
                await stalled()

        monkeypatch.setattr(manager, "_release_leases", stalled_cleanup)
    manager._subscription_ready.set()
    await manager.start()
    try:
        await asyncio.wait_for(started.wait(), 0.5)
        assert old not in manager._socket_auth and 7 not in manager.connections
        await asyncio.wait_for(cancelled.wait(), 0.5)
        await asyncio.sleep(0.02)
        assert len(calls) >= 2 and manager.connections[8] == [("healthy", healthy)]
        assert manager._subscription_ready.is_set()
        old.close.assert_awaited_once_with(code=4001, reason="session invalidated")
        healthy.close.assert_not_awaited()
    finally:
        await manager.stop()


@pytest.mark.parametrize("change", ["version", "role", "sid"])
async def test_delayed_business_event_fences_old_handshake_but_revalidates_new_identity(monkeypatch, change):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    current = row("same-sid")
    old_sid, old_version, old_role = "same-sid", 1, "USER"
    if change == "version":
        current.token_version = 2
    elif change == "role":
        current.role = "BOOSTER"
    else:
        current.sid = "new-sid"
    calls = []
    fake_database(monkeypatch, [current], calls)
    manager = ConnectionManager()
    earlier_epoch = manager.auth_epoch(7)
    # Even without registered sockets the event must fence a stale DB check.
    await manager._local_invalidate_auth(7, 4001, "business mutation")
    assert not calls
    old, fresh = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    assert not await manager.connect(
        7, old, old_sid, auth_epoch=earlier_epoch, token_version=old_version, role=old_role,
    )
    old.close.assert_awaited_once_with(code=4001, reason="session invalidated")
    assert await manager.connect(
        7, fresh, current.sid, auth_epoch=earlier_epoch, token_version=current.token_version, role=current.role,
    )
    assert manager.connections[7] == [(current.sid, fresh)]
    fresh.close.assert_not_awaited()
    await manager.stop()


@pytest.mark.parametrize("failure", ["error", "timeout"])
async def test_business_event_database_failure_still_fails_closed(monkeypatch, failure):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_TIMEOUT_SECONDS", 0.01)
    calls = []

    async def stalled():
        await asyncio.Event().wait()

    fake_database(monkeypatch, [], calls, stalled if failure == "timeout" else ConnectionError("database unavailable"))
    manager = ConnectionManager()
    target, other = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    await manager.connect(7, target, "target", token_version=1, role="USER")
    await manager.connect(8, other, "other", token_version=1, role="USER")
    manager._subscription_ready.set()
    await manager.invalidate_user_connections(7)
    assert calls and 7 not in manager.connections and 8 in manager.connections
    assert manager._subscription_ready.is_set()
    target.close.assert_awaited_once_with(code=4001, reason="session invalidated")
    other.close.assert_not_awaited()
    await manager.stop()


async def test_remote_revocation_fences_admission_without_blocking_subscription_on_sql(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_sql():
        started.set()
        await release.wait()

    fake_database(monkeypatch, [row("old", revoked_at=datetime.now(UTC))], [], slow_sql)
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "old", token_version=1, role="USER")
    epoch = manager.auth_epoch(7)
    try:
        await asyncio.wait_for(manager._apply_remote({
            "op": "invalidate_user", "user_id": 7, "code": 4001, "reason": "logout",
        }), 0.1)
        assert manager.auth_epoch(7) != epoch
        await asyncio.wait_for(started.wait(), 0.5)
        assert not release.is_set() and not socket.close.await_count
        release.set()
        while manager._close_tasks:
            await asyncio.gather(*manager._close_tasks)
        socket.close.assert_awaited_once_with(code=4001, reason="logout")
    finally:
        release.set()
        await manager.stop()


async def test_force_close_rejects_inflight_snapshot_even_when_database_identity_is_still_valid(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    calls = []
    fake_database(monkeypatch, [row("sid")], calls)
    manager = ConnectionManager()
    epoch = manager.auth_epoch(7)
    await manager.close_user_connections(7, 1013, "manual reconnect")
    stale, fresh = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    assert not await manager.connect(7, stale, "sid", auth_epoch=epoch, token_version=1, role="USER")
    assert not calls
    assert await manager.connect(7, fresh, "sid", auth_epoch=manager.auth_epoch(7), token_version=1, role="USER")
    fresh.close.assert_not_awaited()
    await manager.stop()


@pytest.mark.parametrize("failure", ["error", "timeout"])
async def test_database_failure_closes_worker_without_invalidating_healthy_subscription(monkeypatch, failure):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(module, "_AUTH_VALIDATION_TIMEOUT_SECONDS", 0.02)
    calls = []

    async def stalled():
        await asyncio.Event().wait()

    fake_database(
        monkeypatch, [], calls, stalled if failure == "timeout" else ConnectionError("isolated database outage")
    )
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid", token_version=1, role="USER")
    manager._subscription_ready.set()
    await manager.start()
    try:
        for _ in range(60):
            if socket.close.await_count:
                break
            await asyncio.sleep(0.005)
        assert calls and not manager.connections and manager._subscription_ready.is_set()
        socket.close.assert_awaited_once_with(code=1013, reason="session validation unavailable")
    finally:
        await manager.stop()
