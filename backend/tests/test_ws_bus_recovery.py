"""Transient bus recovery preserves transport without weakening revocation."""

import asyncio
import json
from importlib import import_module
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocket

from app.core import redis_client
from app.services.connection_manager import ConnectionManager

module = import_module("app.services.connection_manager")


async def test_short_outage_preserves_sockets_and_revalidates_before_resume(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid", token_version=1, role="USER")
    manager._subscription_ready.set()
    validate = AsyncMock()
    monkeypatch.setattr(manager, "_validate_socket_auth", validate)
    try:
        await manager._fail_closed_bus()
        assert manager.connections[7] and not manager._subscription_ready.is_set()
        await manager.send_to_user(7, {"event": "private"})
        socket.send_json.assert_not_awaited()
        socket.close.assert_not_awaited()
        await manager._restore_bus()
        validate.assert_awaited_once()
        assert manager._subscription_ready.is_set()
        await manager.send_to_user(7, {"event": "resumed"})
        await manager.flush_deliveries()
        socket.send_json.assert_awaited_once_with({"event": "resumed"})
        socket.close.assert_not_awaited()
    finally:
        await manager.stop()


@pytest.mark.parametrize("recover_during_closes", [False, True])
async def test_sustained_outage_detaches_every_identity_before_staggered_close(monkeypatch, recover_during_closes):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(module, "_BUS_RECOVERY_GRACE_SECONDS", 0.01)
    monkeypatch.setattr(module, "_BUS_CLOSE_BATCH_SIZE", 1)
    manager = ConnectionManager()
    sockets = [AsyncMock(spec=WebSocket) for _ in range(3)]
    closing = asyncio.Event()

    async def close(**kwargs):
        assert not manager.connections
        closing.set()

    for socket in sockets:
        socket.close.side_effect = close
    for uid, socket in enumerate(sockets):
        await manager.connect(uid, socket, str(uid))
    try:
        await manager._fail_closed_bus()
        await asyncio.wait_for(closing.wait(), 1)
        assert not manager.connections
        assert not manager._subscription_ready.is_set()
        if recover_during_closes:
            await manager._restore_bus()
            assert manager._subscription_ready.is_set()
        else:
            await manager._bus_failure_task
        while manager._close_tasks:
            await asyncio.gather(*manager._close_tasks)
        for socket in sockets:
            socket.close.assert_awaited_once_with(code=1013, reason="session registry unavailable")
    finally:
        await manager.stop()


async def test_recovery_does_not_mark_bus_ready_when_primary_validation_fails(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    await manager._fail_closed_bus()
    monkeypatch.setattr(manager, "_validate_socket_auth", AsyncMock(side_effect=ConnectionError("primary down")))
    try:
        try:
            await manager._restore_bus()
        except ConnectionError:
            pass
        else:
            raise AssertionError("Recovery must propagate validation failure")
        assert not manager._subscription_ready.is_set()
    finally:
        await manager.stop()


async def test_recovery_removes_revocation_missed_during_gap_before_delivery(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    stale, healthy = AsyncMock(spec=WebSocket), AsyncMock(spec=WebSocket)
    await manager.connect(7, stale, "stale", token_version=1, role="USER")
    await manager.connect(8, healthy, "healthy", token_version=1, role="USER")
    monkeypatch.setattr(manager, "_invalid_socket_auth", AsyncMock(return_value=[(stale, manager._socket_auth[stale])]))
    try:
        await manager._fail_closed_bus()
        await manager._restore_bus()
        assert 7 not in manager.connections and 8 in manager.connections
        await manager.send_to_users([7, 8], {"event": "after-recovery"})
        while manager._close_tasks:
            await asyncio.gather(*manager._close_tasks)
        stale.close.assert_awaited_once_with(code=4001, reason="session invalidated")
        stale.send_json.assert_not_awaited()
        healthy.send_json.assert_awaited_once()
    finally:
        await manager.stop()


@pytest.mark.parametrize("legacy_peer", [False, True])
async def test_targeted_messages_only_publish_to_registered_worker_channels(legacy_peer):
    manager = ConnectionManager()
    published = []

    class Pipeline:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def smembers(self, key):
            pass

        def publish(self, channel, payload):
            published.append((channel, json.loads(payload)))

        def zrangebyscore(self, *args):
            pass

        async def execute(self):
            return [{"worker-a", "dead-worker"}, {"worker-b", "worker-a"},
                    ["worker-a", "worker-b"], ["worker-a"] if legacy_peer else ["worker-a", "worker-b"]]

    class Client:
        def pipeline(self, **kwargs):
            return Pipeline()

        async def publish(self, channel, payload):
            published.append((channel, json.loads(payload)))

    await manager._publish_users(Client(), {"op": "users", "user_ids": [7, 8], "data": {"event": "private"}})
    targets = {channel: payload["user_ids"] for channel, payload in published}
    if legacy_peer:
        assert targets == {manager._channel(): [7, 8]}
    else:
        assert targets == {manager._worker_channel("worker-a"): [7, 8], manager._worker_channel("worker-b"): [8]}
        assert manager._channel() not in targets
