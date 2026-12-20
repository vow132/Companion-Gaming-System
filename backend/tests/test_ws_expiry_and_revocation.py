"""Expiry is local; cross-worker revocation does not rely on periodic SQL."""

import asyncio
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocket, WebSocketDisconnect

from app.api.endpoints import chat
from app.core import redis_client
from app.services.connection_manager import ConnectionManager
from tests.test_redis_shared_state import shared_redis  # noqa: F401 - fixture

manager_module = import_module("app.services.connection_manager")


@pytest.mark.parametrize("earlier", ["session", "token"])
async def test_first_validated_expiry_closes_without_sql_or_heartbeat_extension(monkeypatch, earlier):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)

    def no_database():
        raise AssertionError("No periodic SQL is allowed")

    monkeypatch.setattr(chat.db_session_module, "async_session_factory", no_database)
    now = datetime.now(UTC)
    identity = chat.WebSocketIdentity(
        None,
        "sid",
        now + timedelta(seconds=0.03 if earlier == "session" else 3600),
        time.time() + (0.03 if earlier == "token" else 3600),
    )
    socket = AsyncMock(spec=WebSocket)
    manager = ConnectionManager()
    await manager.connect(7, socket, "sid")
    timer = asyncio.create_task(chat._expire_socket(socket, 7, identity.deadline(), manager))
    for _ in range(4):
        await socket.send_json({"event": "pong"})
        await asyncio.sleep(0.005)
    await asyncio.wait_for(timer, 0.5)
    socket.close.assert_awaited_once_with(code=4001, reason="session expired")
    assert not manager.connections


@pytest.mark.parametrize("earlier", ["session", "token"])
async def test_endpoint_expires_while_receiving_continuous_heartbeats_without_sql(monkeypatch, earlier):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    monkeypatch.setattr(chat, "get_connection_manager", lambda: manager)
    now = datetime.now(UTC)
    identity = chat.WebSocketIdentity(
        SimpleNamespace(id=7, token_version=0, role="USER"),
        "sid",
        now + timedelta(seconds=0.3 if earlier == "session" else 3600),
        time.time() + (0.3 if earlier == "token" else 3600),
        manager.auth_epoch(7),
    )
    monkeypatch.setattr(chat, "_get_websocket_user", AsyncMock(return_value=identity))

    def no_database():
        raise AssertionError("Established socket must not poll SQL")

    monkeypatch.setattr(chat.db_session_module, "async_session_factory", no_database)

    class EndpointSocket:
        client = SimpleNamespace(host="127.0.0.1")

        def __init__(self):
            self.headers = {}
            self.first = True
            self.closed = None
            self.frames = []

        async def accept(self):
            pass

        async def receive_json(self):
            if self.first:
                self.first = False
                return {"event": "auth", "data": {"token": "test"}}
            await asyncio.sleep(0.005)
            if self.closed:
                raise WebSocketDisconnect(self.closed[0])
            return {"event": "ping"}

        async def send_json(self, frame):
            self.frames.append(frame)

        async def close(self, code=1000, reason=""):
            self.closed = code, reason

    socket = EndpointSocket()
    await asyncio.wait_for(chat.chat_websocket(socket), 1)
    assert socket.closed == (4001, "session expired")
    assert any(frame["event"] == "pong" for frame in socket.frames)
    assert not manager.connections
    await manager.stop()


@pytest.mark.parametrize("scope", ["session", "user"])
async def test_revocation_during_handshake_cannot_admit_an_old_snapshot(monkeypatch, scope):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    epoch = manager.auth_epoch(7)
    if scope == "session":
        await manager.close_session(7, "old", 4001, "logout")
    else:
        await manager.close_user_connections(7, 4001, "password changed")
    socket = AsyncMock(spec=WebSocket)
    assert not await manager.connect(7, socket, "old", auth_epoch=epoch)
    assert not manager.connections
    socket.close.assert_awaited_once_with(code=4001, reason="session invalidated")


async def test_lost_revocation_bus_detaches_existing_sockets(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(manager_module, "_BUS_RECOVERY_GRACE_SECONDS", 0)
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid")
    await manager._fail_closed_bus()
    await manager._bus_failure_task
    while manager._close_tasks:
        await asyncio.gather(*manager._close_tasks)
    assert not manager.connections and not manager._subscription_ready.is_set()
    socket.close.assert_awaited_once_with(code=1013, reason="session registry unavailable")


@pytest.mark.parametrize("operation", ["publish", "presence"])
async def test_redis_failure_detaches_connections_and_blocks_admission_until_resubscribed(monkeypatch, operation):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(manager_module, "_BUS_RECOVERY_GRACE_SECONDS", 0)
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid")
    manager._subscription_ready.set()
    client = AsyncMock()
    client.publish.side_effect = ConnectionError("test Redis outage")
    manager._pubsub_client = AsyncMock()
    monkeypatch.setattr(redis_client, "get_redis", lambda: client)
    if operation == "publish":
        assert not await manager._publish({"op": "test"})
        await manager._bus_failure_task
        while manager._close_tasks:
            await asyncio.gather(*manager._close_tasks)
    else:
        monkeypatch.setattr(manager, "_refresh_presence", AsyncMock(side_effect=ConnectionError("test Redis outage")))
        task = asyncio.create_task(manager._presence_loop())
        try:
            for _ in range(100):
                if socket.close.await_count:
                    break
                await asyncio.sleep(0.005)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert not manager.connections and not manager._subscription_ready.is_set()
    socket.close.assert_awaited_once_with(code=1013, reason="session registry unavailable")
    manager._pubsub_client.aclose.assert_awaited()
    monkeypatch.setattr(manager_module, "_SUBSCRIPTION_WAIT_SECONDS", 0.01)
    fresh = AsyncMock(spec=WebSocket)
    assert not await manager.connect(7, fresh, "fresh-sid", auth_epoch=manager.auth_epoch(7))
    fresh.close.assert_awaited_once_with(code=1013, reason="session registry unavailable")


async def test_revocation_generation_never_reverts_after_time_or_memory_cleanup(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(manager_module, "_AUTH_GUARD_LIMIT", 2)
    manager = ConnectionManager()
    epoch = manager.auth_epoch(7)
    await manager.close_session(7, "old", 4001, "logout")
    await manager.close_session(8, "other", 4001, "logout")
    await manager.close_session(9, "other", 4001, "logout")
    assert len(manager._auth_epochs) <= 2
    socket = AsyncMock(spec=WebSocket)
    assert not await manager.connect(7, socket, "old", auth_epoch=epoch)
    fresh = AsyncMock(spec=WebSocket)
    assert await manager.connect(7, fresh, "validated-new", auth_epoch=manager.auth_epoch(7))
    await manager.stop()


def test_validated_deadline_does_not_extend_when_wall_clock_moves_backwards(monkeypatch):
    now = time.time()
    identity = chat.WebSocketIdentity(None, "sid", datetime.fromtimestamp(now + 10, UTC), now + 5)
    first = identity.deadline()
    monkeypatch.setattr(chat.time, "time", lambda: now - 3600)
    assert identity.deadline() == first


async def test_auth_database_timeout_closes_and_cancels_pending_validation(monkeypatch):
    manager = ConnectionManager()
    monkeypatch.setattr(chat, "get_connection_manager", lambda: manager)
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(chat, "WS_AUTH_DATABASE_TIMEOUT_SECONDS", 0.02)
    cancelled = asyncio.Event()

    async def stalled(token):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(chat, "_get_websocket_user", stalled)
    socket = AsyncMock(spec=WebSocket)
    socket.receive_json.return_value = {"event": "auth", "data": {"token": "token"}}
    assert await chat._authenticate_websocket(socket) is None
    assert cancelled.is_set()
    socket.close.assert_awaited_once_with(code=1013, reason="authentication unavailable")


async def test_local_revocation_does_not_wait_for_stalled_publish(monkeypatch):
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid")
    release = asyncio.Event()

    async def publish(message):
        await release.wait()
        return True

    monkeypatch.setattr(manager, "_publish", publish)
    operation = asyncio.create_task(manager.close_user_connections(7, 4001, "password changed"))
    try:
        for _ in range(20):
            if not manager.connections:
                break
            await asyncio.sleep(0.005)
        assert not manager.connections and not operation.done()
        await asyncio.sleep(0.005)
        socket.close.assert_awaited_once_with(code=4001, reason="password changed")
    finally:
        release.set()
        await operation


@pytest.mark.parametrize("failure", ["disconnect", "silent-pong-loss"])
async def test_subscriber_failure_closes_worker_and_requires_a_new_subscription(monkeypatch, failure):
    from redis.asyncio import Redis

    manager = ConnectionManager()
    monkeypatch.setattr(manager_module, "_BUS_RECOVERY_GRACE_SECONDS", 0.02)
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    socket = AsyncMock(spec=WebSocket)
    await manager.connect(7, socket, "sid")
    old_epoch = manager.auth_epoch(7)
    closed = asyncio.Event()

    async def close(**kwargs):
        closed.set()

    socket.close.side_effect = close
    monkeypatch.setattr(manager_module, "_SUBSCRIPTION_PONG_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(manager_module, "_SUBSCRIPTION_HEARTBEAT_SECONDS", 0.01)
    reconnect_allowed = asyncio.Event()

    class PubSub:
        def __init__(self, number):
            self.number = number
            self.first = True
            self.nonce = None

        async def subscribe(self, *channels):
            if self.number > 1:
                await reconnect_allowed.wait()

        async def ping(self, nonce):
            self.nonce = nonce

        async def get_message(self, **kwargs):
            if self.first:
                self.first = False
                return {"type": "subscribe"}
            await asyncio.sleep(0.005)
            if self.number == 1:
                if failure == "disconnect":
                    raise ConnectionError("test subscriber disconnect")
                return None
            return {"type": "pong", "data": self.nonce}

    class Client:
        def __init__(self, number):
            self.number = number

        def pubsub(self, **kwargs):
            return PubSub(self.number)

        async def aclose(self):
            return None

    created = []

    def create(*args, **kwargs):
        client = Client(len(created) + 1)
        created.append(client)
        return client

    monkeypatch.setattr(Redis, "from_url", create)
    subscriber = asyncio.create_task(manager._subscribe_loop())
    try:
        await asyncio.wait_for(closed.wait(), 2)
        assert not manager.connections and not manager._subscription_ready.is_set()
        socket.close.assert_awaited_once_with(code=1013, reason="session registry unavailable")
        assert manager.auth_epoch(7) != old_epoch
        reconnect_allowed.set()
        await asyncio.wait_for(manager._subscription_ready.wait(), 2)
    finally:
        subscriber.cancel()
        with pytest.raises(asyncio.CancelledError):
            await subscriber


@pytest.mark.usefixtures("shared_redis")
async def test_session_revoke_reaches_a_separate_process_without_sql():
    from app.core.config import settings

    parent = ConnectionManager()
    await parent.start()
    script = r"""
import asyncio,json
from app.core import redis_client
from app.db import session
from app.services.connection_manager import ConnectionManager
def no_sql(): raise AssertionError("revocation must not poll SQL")
session.async_session_factory=no_sql
class Socket:
    def __init__(self): self.closed=asyncio.Event()
    async def close(self,code=1000,reason=""):
        print(json.dumps({"code":code,"reason":reason}),flush=True)
        self.closed.set()
    async def send_json(self,data): pass
async def main():
    manager=ConnectionManager()
    await manager.start()
    await asyncio.wait_for(manager._subscription_ready.wait(),5)
    ws=Socket()
    assert await manager.connect(42,ws,"cross-process-session",auth_epoch=manager.auth_epoch(42))
    print("READY",flush=True)
    await asyncio.wait_for(ws.closed.wait(),10)
    assert 42 not in manager.connections
    await manager.stop()
    await redis_client.close_redis()
asyncio.run(main())
"""
    environment = {**os.environ, "REDIS_URL": settings.REDIS_URL, "REDIS_KEY_PREFIX": settings.REDIS_KEY_PREFIX}
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        cwd=str(Path(__file__).resolve().parents[1]),
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        assert (await asyncio.wait_for(process.stdout.readline(), 8)).strip() == b"READY"
        await parent.close_session(42, "cross-process-session", 4001, "logout")
        output, errors = await asyncio.wait_for(process.communicate(), 8)
        assert process.returncode == 0, errors.decode()
        assert b'"code": 4001' in output and b'"reason": "logout"' in output
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        await parent.stop()


@pytest.mark.usefixtures("shared_redis")
async def test_real_subscriber_disconnect_preserves_worker_and_recovers():
    shared = redis_client.get_redis()
    manager = ConnectionManager()
    socket = AsyncMock(spec=WebSocket)
    try:
        await manager.start()
        await asyncio.wait_for(manager._subscription_ready.wait(), 5)
        epoch = manager.auth_epoch(7)
        assert await manager.connect(7, socket, "sid", auth_epoch=epoch)
        clients = await shared.client_list()
        subscriber = next(client for client in clients if client["name"] == f"ws-revocations-{manager._worker_id}")
        assert await shared.execute_command("CLIENT", "KILL", "ID", subscriber["id"]) == 1
        for _ in range(100):
            if manager.auth_epoch(7) != epoch:
                break
            await asyncio.sleep(0.01)
        assert manager.auth_epoch(7) != epoch
        await asyncio.wait_for(manager._subscription_ready.wait(), 3)
        assert manager.connections[7] == [("sid", socket)]
        socket.close.assert_not_awaited()
        fresh = AsyncMock(spec=WebSocket)
        assert await manager.connect(7, fresh, "validated-new-sid", auth_epoch=manager.auth_epoch(7))
    finally:
        await manager.stop()
