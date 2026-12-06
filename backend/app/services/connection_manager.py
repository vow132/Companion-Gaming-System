"""
Connection manager module.
Handles WebSocket connection lifecycle and message broadcasting.
"""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections import deque

from fastapi import WebSocket
from sqlalchemy import select

from app.core import redis_client
from app.core.config import settings
from app.db import session as db_session_module
from app.models.chat import ConversationParticipant
from app.models.chat import Conversation
from app.services.order_access import conversation_claim_access

logger = logging.getLogger(__name__)

# 跨进程扇出：每个 worker 订阅同一频道，只投递给本进程持有的套接字。
_PRESENCE_TTL_SECONDS = 60
_PRESENCE_HEARTBEAT_SECONDS = 15

# 单个慢客户端的发送超时：到点弃单关连接，绝不拖累其他接收者，
# 也不会把发起请求的事务拖在原地等一个卡死的套接字。
_SEND_TIMEOUT_SECONDS = 5.0
_REMOTE_QUEUE_LIMIT = 32

# One expiring Redis member per socket. Use Redis time so peers do not need
# synchronized clocks. A lost lease must pass admission again.
_SOCKET_LEASE = """
redis.replicate_commands()
local now = tonumber(redis.call('TIME')[1])
local ttl = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if not redis.call('ZSCORE', KEYS[1], ARGV[1]) then
    if ARGV[4] == 'renew' or redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
        return 0
    end
end
redis.call('ZADD', KEYS[1], now + ttl, ARGV[1])
redis.call('EXPIRE', KEYS[1], ttl)
return 1
"""


def _apply_cache_invalidation(name: str) -> None:
    if name == "hall_sort":
        from app.services.site_setting_service import invalidate_hall_sort_cache

        invalidate_hall_sort_cache()
    elif name == "storage":
        from app.services.storage_service import invalidate_storage_config_cache

        invalidate_storage_config_cache()


class ConnectionManager:
    """WebSocket 连接管理器。

    同一用户允许多条并存连接（多标签页/多端），新连接不再挤掉旧连接——
    旧实现会让开两个标签页的用户陷入「互踢-重连」死循环。
    """

    def __init__(self) -> None:
        # user_id -> [(sid, websocket), ...]
        self.connections: dict[int, list[tuple[str, WebSocket]]] = {}
        self._lock = asyncio.Lock()
        self._worker_id = uuid.uuid4().hex
        self._tasks: list[asyncio.Task] = []
        self._pubsub_client = None
        self._leases: dict[WebSocket, tuple[int, str, float]] = {}
        self._outboxes: dict[WebSocket, deque[dict]] = {}
        self._writers: dict[WebSocket, asyncio.Task] = {}
        self._dropping: set[WebSocket] = set()
        self._close_tasks: set[asyncio.Task] = set()

    # ── 跨进程（Redis）支持 ───────────────────────────────────────────

    def _channel(self) -> str:
        return redis_client.key("ws", "events")

    def _presence_key(self, worker_id: str | None = None) -> str:
        return redis_client.key("ws", "online", worker_id or self._worker_id)

    def _workers_key(self) -> str:
        return redis_client.key("ws", "workers")

    async def start(self) -> None:
        """配置了 Redis 时启动订阅与在线心跳；未配置时什么都不做。"""
        if redis_client.get_redis() is None or self._tasks:
            return
        self._tasks = [
            asyncio.create_task(self._subscribe_loop()),
            asyncio.create_task(self._presence_loop()),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks = []
        for user_id in list(self.connections):
            await self.disconnect(user_id)
        if self._close_tasks:
            await asyncio.gather(*self._close_tasks, return_exceptions=True)
        client = redis_client.get_redis()
        if client is not None:
            with contextlib.suppress(Exception):
                await client.delete(self._presence_key())
                await client.zrem(self._workers_key(), self._worker_id)
        if self._pubsub_client is not None:
            with contextlib.suppress(Exception):
                await self._pubsub_client.aclose()
            self._pubsub_client = None

    async def _publish(self, message: dict) -> bool:
        """发布到其他 worker；返回是否已交给 Redis（失败时调用方只做本地投递）。"""
        client = redis_client.get_redis()
        if client is None:
            return False
        try:
            await client.publish(
                self._channel(),
                json.dumps({**message, "origin": self._worker_id}, ensure_ascii=False, default=str),
            )
            return True
        except Exception:  # noqa: BLE001
            logger.warning("WebSocket fanout publish failed", exc_info=True)
            return False

    async def _subscribe_loop(self) -> None:
        from redis.asyncio import Redis

        backoff = 1.0
        while True:
            try:
                # 重连前关掉上一次的客户端，Redis 抖动期间不会泄漏连接。
                if self._pubsub_client is not None:
                    with contextlib.suppress(Exception):
                        await self._pubsub_client.aclose()
                # 订阅连接要长时间阻塞读，不能复用带 socket_timeout 的共享客户端；
                # health_check_interval 让半开连接（NAT/防火墙超时）被及时发现。
                self._pubsub_client = Redis.from_url(
                    settings.REDIS_URL, decode_responses=True, health_check_interval=30
                )
                pubsub = self._pubsub_client.pubsub(ignore_subscribe_messages=True)
                await pubsub.subscribe(self._channel())
                backoff = 1.0
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        payload = json.loads(message["data"])
                    except (TypeError, ValueError):
                        continue
                    if payload.get("origin") == self._worker_id:
                        continue
                    await self._apply_remote(payload)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("WebSocket fanout subscriber error; retrying", exc_info=True)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _apply_remote(self, payload: dict) -> None:
        op = payload.get("op")
        try:
            if op in {"users", "broadcast"}:
                users = self.connections if op == "broadcast" else {int(uid) for uid in payload["user_ids"]}
                for uid in users:
                    for _sid, ws in self.connections.get(uid, ()):
                        self._enqueue_remote(uid, ws, payload["data"])
            elif op == "close_user":
                await self._local_close_user(
                    int(payload["user_id"]), int(payload["code"]), str(payload["reason"]), background=True
                )
            elif op == "invalidate":
                _apply_cache_invalidation(str(payload.get("name") or ""))
            elif op == "close_session":
                await self._local_close_session(
                    int(payload["user_id"]),
                    str(payload["sid"]),
                    int(payload["code"]),
                    str(payload["reason"]), background=True,
                )
        except Exception:  # noqa: BLE001
            logger.warning("Failed to apply remote WebSocket op %s", op, exc_info=True)

    def _enqueue_remote(self, uid: int, ws: WebSocket, data: dict) -> None:
        # Subscription delivery never waits for network I/O. One bounded FIFO
        # per socket preserves publish order and caps memory for slow readers.
        if ws in self._dropping:
            return
        pending = self._outboxes.setdefault(ws, deque())
        if len(pending) >= _REMOTE_QUEUE_LIMIT:
            self._dropping.add(ws)
            task = asyncio.create_task(self._drop_socket(uid, ws, 1013, "receiver too slow"))
            self._close_tasks.add(task)
            task.add_done_callback(self._close_tasks.discard)
            return
        pending.append(data)
        if ws not in self._writers:
            self._writers[ws] = asyncio.create_task(self._drain_remote(uid, ws, pending))

    async def _drain_remote(self, uid: int, ws: WebSocket, pending: deque[dict]) -> None:
        try:
            while pending and ws not in self._dropping:
                if not await self._send_and_prune(uid, ws, pending.popleft()):
                    break
        finally:
            self._writers.pop(ws, None)
            self._outboxes.pop(ws, None)

    async def _drop_socket(self, uid: int, ws: WebSocket, code: int, reason: str) -> None:
        try:
            await self.disconnect(uid, ws)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ws.close(code=code, reason=reason), _SEND_TIMEOUT_SECONDS)
        finally:
            self._dropping.discard(ws)

    async def publish_cache_invalidation(self, name: str) -> None:
        """通知其他 worker 丢弃某个进程内缓存（本进程由调用方自行失效）。"""
        await self._publish({"op": "invalidate", "name": name})

    async def _presence_loop(self) -> None:
        while True:
            try:
                await self._refresh_presence()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("WebSocket presence heartbeat failed", exc_info=True)
                expired = [(uid, ws) for ws, (uid, _, deadline) in self._leases.items()
                           if time.monotonic() >= deadline]
                await asyncio.gather(*(self._drop_socket(uid, ws, 1013, "lease expired") for uid, ws in expired))
            await asyncio.sleep(_PRESENCE_HEARTBEAT_SECONDS)

    async def _refresh_presence(self) -> None:
        client = redis_client.get_redis()
        if client is None:
            return
        async with self._lock:
            user_ids = [str(uid) for uid in self.connections]
            leases = list(self._leases.items())
        deadline = time.monotonic() + _PRESENCE_TTL_SECONDS
        if leases:
            async with client.pipeline(transaction=False) as renewals:
                for _ws, (uid, member, _) in leases:
                    renewals.eval(_SOCKET_LEASE, 1, redis_client.key("ws", "slots", uid),
                                  member, settings.WS_MAX_CONNECTIONS_PER_USER, _PRESENCE_TTL_SECONDS, "renew")
                renewed = await renewals.execute()
            for (ws, lease), ok in zip(leases, renewed):
                if self._leases.get(ws) != lease:
                    continue
                uid, member, _ = lease
                if ok:
                    self._leases[ws] = (uid, member, deadline)
                else:
                    await self._drop_socket(uid, ws, 1013, "lease expired")
            user_ids = [str(uid) for uid in self.connections]
        key = self._presence_key()
        async with client.pipeline(transaction=True) as pipe:
            pipe.delete(key)
            if user_ids:
                pipe.sadd(key, *user_ids)
            pipe.expire(key, _PRESENCE_TTL_SECONDS)
            now = time.time()
            pipe.zremrangebyscore(self._workers_key(), "-inf", now - _PRESENCE_TTL_SECONDS)
            pipe.zadd(self._workers_key(), {self._worker_id: now})
            await pipe.execute()

    async def _presence_add(self, user_id: int) -> None:
        client = redis_client.get_redis()
        if client is None:
            return
        with contextlib.suppress(Exception):
            async with client.pipeline(transaction=False) as pipe:
                pipe.sadd(self._presence_key(), str(user_id))
                pipe.expire(self._presence_key(), _PRESENCE_TTL_SECONDS)
                await pipe.execute()

    async def _presence_remove(self, user_id: int) -> None:
        client = redis_client.get_redis()
        if client is None:
            return
        with contextlib.suppress(Exception):
            await client.srem(self._presence_key(), str(user_id))

    async def connect(
        self, user_id: int, websocket: WebSocket, sid: str = ""
    ) -> bool:
        """注册一条用户连接。

        调用方须已完成 ``websocket.accept()``；对已接受的套接字二次
        accept 会触发 ASGI 协议错误（Expected ... got 'websocket.accept'）。

        ``sid`` 是设备会话 ID（``user_sessions.sid``），用于按设备精确关闭；
        默认空串只用于不关心设备维度的调用方（例如连接管理器的单元测试）。
        """
        limit = max(1, int(settings.WS_MAX_CONNECTIONS_PER_USER))
        client = redis_client.get_redis()
        if client is not None:
            member = uuid.uuid4().hex
            deadline = time.monotonic() + _PRESENCE_TTL_SECONDS
            try:
                admitted = await client.eval(_SOCKET_LEASE, 1, redis_client.key("ws", "slots", user_id),
                                             member, limit, _PRESENCE_TTL_SECONDS, "claim")
            except Exception:
                logger.warning("Cannot register distributed socket lease", exc_info=True)
                await websocket.close(code=1013, reason="connection registry unavailable")
                return False
            if not admitted:
                await websocket.close(code=4003, reason="too many connections")
                return False
            self._leases[websocket] = (user_id, member, deadline)
        evicted: list[WebSocket] = []
        async with self._lock:
            sockets = self.connections.setdefault(user_id, [])
            first = not sockets
            sockets.append((sid, websocket))
            # 单用户连接数上限：超出时关闭最早的连接，防止脚本/异常客户端
            # 无限开连接把进程内存和扇出成本拖垮。
            while client is None and len(sockets) > limit:
                evicted.append(sockets.pop(0)[1])
        for old in evicted:
            await self._release_sockets([old])
            with contextlib.suppress(Exception):
                await old.close(code=4003, reason="too many connections")
        if first:
            await self._presence_add(user_id)
        return True

    async def _release_sockets(self, sockets: list[WebSocket]) -> None:
        # Detach before awaiting Redis, so a removed socket cannot resume delivery.
        leases = []
        for ws in sockets:
            writer = self._writers.pop(ws, None)
            if writer and writer is not asyncio.current_task():
                writer.cancel()
            self._outboxes.pop(ws, None)
            lease = self._leases.pop(ws, None)
            if lease:
                leases.append(lease)
        if leases:
            client = redis_client.get_redis()
            if client is not None:
                with contextlib.suppress(Exception):
                    async with client.pipeline(transaction=False) as pipe:
                        for uid, member, _ in leases:
                            pipe.zrem(redis_client.key("ws", "slots", uid), member)
                        await pipe.execute()

    async def disconnect(self, user_id: int, websocket: WebSocket | None = None) -> None:
        """移除一条连接；websocket 为 None 时移除该用户全部连接。"""
        gone = False
        async with self._lock:
            if websocket is None:
                removed = [ws for _, ws in self.connections.pop(user_id, ())]
                gone = bool(removed)
            else:
                sockets = self.connections.get(user_id)
                if not sockets:
                    return
                removed = [ws for _, ws in sockets if ws is websocket]
                remaining = [item for item in sockets if item[1] is not websocket]
                if remaining:
                    self.connections[user_id] = remaining
                else:
                    self.connections.pop(user_id, None)
                    gone = True
        await self._release_sockets(removed)
        if gone:
            await self._presence_remove(user_id)

    async def _send_and_prune(self, user_id: int, websocket: WebSocket, data: dict) -> bool:
        """向单条连接发送；超时/失败即关闭并摘除该连接。"""
        try:
            await asyncio.wait_for(
                websocket.send_json(data), timeout=_SEND_TIMEOUT_SECONDS
            )
            return True
        except Exception:
            await self._drop_socket(user_id, websocket, 1011, "send failed or timed out")
            return False

    async def close_user_connections(
        self,
        user_id: int,
        code: int = 4001,
        reason: str = "session invalidated",
    ) -> int:
        """关闭该用户在**所有** worker 上的连接；返回本进程关闭的连接数。"""
        await self._publish(
            {"op": "close_user", "user_id": user_id, "code": code, "reason": reason}
        )
        return await self._local_close_user(user_id, code, reason)

    async def _local_close_user(
        self,
        user_id: int,
        code: int = 4001,
        reason: str = "session invalidated",
        *, background: bool = False,
    ) -> int:
        """主动关闭某用户的全部连接（会话失效时用）。

        返回被关闭的连接数。会话版本变更后 HTTP 请求会立刻 401，但**已经
        建立的 WebSocket 不会自己断**——那端的页面恰好靠 WS 推送活着、
        可能长时间不发 HTTP 请求，会一直挂着收通知和聊天消息。所以必须
        由服务端主动关。

        这里连发起改密码的那台设备也一起关，客户端收到 4001 后会先验证
        自己的会话：仍有效就用新令牌重连（操作者不掉线），已失效就登出
        跳登录页（其他设备）。不在服务端区分"谁是自己"的原因：WebSocket
        认证用的令牌是建连时捕获的，页面积累几轮刷新后它必然早于当前 HTTP
        令牌，按令牌匹配会误关操作者本人。
        """
        async with self._lock:
            sockets = [ws for _sid, ws in self.connections.pop(user_id, ())]
        if not sockets:
            return 0
        await self._release_sockets(sockets)
        await self._presence_remove(user_id)
        return await self._close_detached(sockets, code, reason, background)

    async def _close_detached(self, sockets, code, reason, background):
        async def close(ws):
            try:
                await asyncio.wait_for(ws.close(code=code, reason=reason), _SEND_TIMEOUT_SECONDS)
                return True
            except Exception:
                return False

        if background:
            for ws in sockets:
                task = asyncio.create_task(close(ws))
                self._close_tasks.add(task)
                task.add_done_callback(self._close_tasks.discard)
            return len(sockets)
        return sum(await asyncio.gather(*(close(ws) for ws in sockets)))

    async def close_session(
        self,
        user_id: int,
        sid: str,
        code: int = 4002,
        reason: str = "device limit",
    ) -> int:
        """只关闭某台设备的连接（同时在线设备超限 / 登出 / 改密码被踢）。"""
        await self._publish(
            {"op": "close_session", "user_id": user_id, "sid": sid, "code": code, "reason": reason}
        )
        return await self._local_close_session(user_id, sid, code, reason)

    async def _local_close_session(
        self,
        user_id: int,
        sid: str,
        code: int = 4002,
        reason: str = "device limit",
        *, background: bool = False,
    ) -> int:
        gone = False
        async with self._lock:
            sockets = self.connections.get(user_id) or []
            targets = [ws for item_sid, ws in sockets if item_sid == sid]
            if targets:
                remaining = [item for item in sockets if item[0] != sid]
                if remaining:
                    self.connections[user_id] = remaining
                else:
                    self.connections.pop(user_id, None)
                    gone = True
        if not targets:
            return 0
        await self._release_sockets(targets)
        if gone:
            await self._presence_remove(user_id)
        return await self._close_detached(targets, code, reason, background)

    async def send_to_user(self, user_id: int, data: dict) -> None:
        """向用户的全部在线连接（所有 worker）并发发送。"""
        await self.send_to_users([user_id], data)

    async def send_to_users(self, user_ids: list[int], data: dict) -> None:
        """同一份数据发给多个用户：跨进程只发布一条消息。"""
        if not user_ids:
            return
        await self._publish({"op": "users", "user_ids": list(user_ids), "data": data})
        await self._local_send_to_users(user_ids, data)

    async def _local_send_to_users(self, user_ids: list[int], data: dict) -> None:
        async with self._lock:
            socket_pairs = [
                (uid, ws)
                for uid in user_ids
                for _sid, ws in list(self.connections.get(uid, ()))
            ]
        if not socket_pairs:
            return
        await asyncio.gather(
            *(self._send_and_prune(uid, ws, data) for uid, ws in socket_pairs)
        )

    async def online_user_ids(self) -> set[int]:
        """当前在线用户 ID 快照（配置 Redis 时为全部 worker 的并集）。

        调用方（新单通知卡片按档位分组）只拿到一份拷贝，不直接读
        ``connections``，避免在扇出过程中看到稍后被摘除的连接而产生悬挂引用。
        """
        async with self._lock:
            local = set(self.connections.keys())
        client = redis_client.get_redis()
        if client is None:
            return local
        try:
            workers = await client.zrangebyscore(
                self._workers_key(), time.time() - _PRESENCE_TTL_SECONDS, "+inf"
            )
            keys = [self._presence_key(w) for w in workers if w != self._worker_id]
            if keys:
                members = await client.sunion(keys)
                local |= {int(m) for m in members}
        except Exception:  # noqa: BLE001 - 退回本进程在线集合
            logger.warning("Redis online-user lookup failed", exc_info=True)
        return local

    async def broadcast(self, data: dict) -> None:
        """Broadcast a small platform-wide event to every connected client."""
        await self._publish({"op": "broadcast", "data": data})
        await self._local_broadcast(data)

    async def _local_broadcast(self, data: dict) -> None:
        async with self._lock:
            socket_pairs = [
                (user_id, websocket)
                for user_id, sockets in self.connections.items()
                for _sid, websocket in list(sockets)
            ]
        if not socket_pairs:
            return
        await asyncio.gather(
            *(
                self._send_and_prune(user_id, websocket, data)
                for user_id, websocket in socket_pairs
            ),
            return_exceptions=True,
        )

    async def send_to_conversation(
        self,
        conversation_id: int,
        data: dict,
        exclude_user_id: int | None = None,
    ) -> None:
        """向会话中的在线参与者并发广播消息。"""
        # 调用时再取工厂：测试/运维替换 app.db.session.async_session_factory 后立即生效
        async with db_session_module.async_session_factory() as session:
            result = await session.execute(
                select(ConversationParticipant.user_id).join(Conversation).where(
                    ConversationParticipant.conversation_id == conversation_id,
                    conversation_claim_access(ConversationParticipant.user_id),
                )
            )
            participant_ids = list(dict.fromkeys(result.scalars().all()))

        targets = [uid for uid in participant_ids if uid != exclude_user_id]
        if not targets:
            return
        await self.send_to_users(targets, data)

    async def send_notification(self, user_id: int, notification: dict) -> None:
        """向用户推送实时通知事件。"""
        await self.send_to_user(user_id, {
            "event": "notification",
            "data": notification,
        })


connection_manager = ConnectionManager()


def get_connection_manager() -> ConnectionManager:
    """获取全局连接管理器单例。"""
    return connection_manager
