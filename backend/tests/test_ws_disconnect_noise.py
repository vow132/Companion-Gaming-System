"""WebSocket 断线与准入回归。直接驱动端点并检查发给客户端的帧。"""

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocket, WebSocketDisconnect

from app.api.endpoints import chat
from app.services.connection_manager import ConnectionManager


@pytest.fixture
def socket():
    return AsyncMock(spec=WebSocket)


async def test_disconnect_before_auth_never_sends_close(socket):
    socket.receive_json.side_effect = WebSocketDisconnect(1005)
    await chat.chat_websocket(socket)
    socket.accept.assert_awaited_once()
    socket.close.assert_not_awaited()
    socket.send_json.assert_not_awaited()


@pytest.mark.parametrize("error", [TimeoutError(), ValueError("invalid JSON")])
async def test_auth_timeout_or_invalid_json_closes_once(socket, error):
    socket.receive_json.side_effect = error
    await chat.chat_websocket(socket)
    socket.close.assert_awaited_once_with(code=1008, reason="认证超时或格式无效")
    socket.send_json.assert_not_awaited()


@pytest.fixture
def manager(monkeypatch):
    manager = AsyncMock(spec=ConnectionManager)
    manager.connect.return_value = True
    monkeypatch.setattr(chat, "get_connection_manager", lambda: manager)
    identity = chat.WebSocketIdentity(
        SimpleNamespace(id=7, token_version=0, role="USER"),
        "session",
        datetime.now(UTC) + timedelta(hours=1),
        time.time() + 3600,
    )
    monkeypatch.setattr(chat, "_get_websocket_user", AsyncMock(return_value=identity))
    return manager


AUTH = {"event": "auth", "data": {"token": "test-token"}}


async def test_capacity_refusal_does_not_acknowledge_authentication(socket, manager):
    socket.receive_json.return_value = AUTH
    manager.connect.return_value = False
    await chat.chat_websocket(socket)
    manager.connect.assert_awaited_once_with(7, socket, "session", auth_epoch=None, token_version=0, role="USER")
    socket.send_json.assert_not_awaited()
    socket.close.assert_not_awaited()
    manager.disconnect.assert_not_awaited()


async def test_disconnect_during_auth_ack_deregisters_once(socket, manager):
    socket.receive_json.return_value = AUTH
    socket.send_json.side_effect = WebSocketDisconnect(1005)
    await chat.chat_websocket(socket)
    socket.send_json.assert_awaited_once()
    socket.close.assert_not_awaited()
    manager.disconnect.assert_awaited_once_with(7, socket)


async def test_disconnect_during_idle_close_deregisters_once(socket, manager):
    socket.receive_json.side_effect = [AUTH, TimeoutError()]
    socket.close.side_effect = WebSocketDisconnect(1005)
    await chat.chat_websocket(socket)
    assert socket.send_json.await_args.args[0]["event"] == "auth_ok"
    socket.close.assert_awaited_once_with(code=1000, reason="心跳超时")
    manager.disconnect.assert_awaited_once_with(7, socket)
