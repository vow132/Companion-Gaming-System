"""
Connection manager module.
Handles WebSocket connection lifecycle and message broadcasting.
"""

import asyncio
import contextlib
import json
import logging
import random
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import WebSocket
from sqlalchemy import select

from app.core import redis_client
from app.core.config import settings
from app.db import session as db_session_module
from app.models.chat import Conversation, ConversationParticipant
from app.models.user import User
from app.models.user_session import UserSession
from app.services.order_access import conversation_claim_access

logger = logging.getLogger(__name__)

# 跨进程扇出：每个 worker 订阅同一频道，只投递给本进程持有的套接字。
_PRESENCE_TTL_SECONDS = 60
_PRESENCE_HEARTBEAT_SECONDS = 15

# 单个慢客户端的发送超时：到点弃单关连接，绝不拖累其他接收者，
# 也不会把发起请求的事务拖在原地等一个卡死的套接字。
_SEND_TIMEOUT_SECONDS = 5.0
_REMOTE_QUEUE_LIMIT = 32
_AUTH_GUARD_LIMIT = 20_000
_SUBSCRIPTION_WAIT_SECONDS = 5.0
_SUBSCRIPTION_HEARTBEAT_SECONDS = 5.0
_SUBSCRIPTION_PONG_TIMEOUT_SECONDS = 5.0
_AUTH_VALIDATION_INTERVAL_SECONDS = float(settings.WS_AUTH_VALIDATION_INTERVAL_SECONDS)
_AUTH_VALIDATION_BATCH_SIZE = 500
_AUTH_VALIDATION_TIMEOUT_SECONDS = 5.0
_BUS_RECOVERY_GRACE_SECONDS = 8.0
_BUS_CLOSE_BATCH_SIZE = 50
_PRESENCE_REMOVE_TIMEOUT_SECONDS = 1.0
_PRESENCE_BATCH_SIZE = 500


@dataclass(frozen=True)
class SocketAuthSnapshot:
    user_id: int
    sid: str
    token_version: int
    role: str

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
        self._subscription_ready = asyncio.Event()
        self._auth_generation = 0
        self._auth_epochs: dict[int, int] = {}
        self._forced_auth_epochs: dict[int, int] = {}
        self._socket_auth: dict[WebSocket, SocketAuthSnapshot] = {}
        self._bus_unavailable_since: float | None = None
        self._bus_failure_task: asyncio.Task | None = None

    def _invalidate_auth(self, user_id: int) -> None:
        # Generations never expire back to zero: a stalled pre-revocation
        # handshake must remain invalid even after time passes or memory pruning.
        if user_id not in self._auth_epochs and len(self._auth_epochs) >= _AUTH_GUARD_LIMIT:
            self._auth_generation += 1
            self._auth_epochs.clear()
            self._forced_auth_epochs.clear()
        self._auth_epochs[user_id] = self._auth_epochs.get(user_id, 0) + 1

    def auth_epoch(self, user_id: int) -> tuple[int, int]:
        return self._auth_generation, self._auth_epochs.get(user_id, 0)

    async def _fail_closed_bus(self):
        """Fence admission immediately, allowing a short, bounded reconnect window."""
        self._subscription_ready.clear()
        if self._bus_unavailable_since is None:
            self._bus_unavailable_since = time.monotonic()
            self._auth_generation += 1
        if self._bus_failure_task is None or self._bus_failure_task.done():
            self._bus_failure_task = asyncio.create_task(self._close_after_bus_grace())

    async def _close_after_bus_grace(self) -> None:
        since = self._bus_unavailable_since
        await asyncio.sleep(max(0.0, _BUS_RECOVERY_GRACE_SECONDS - (time.monotonic() - since)))
        if since != self._bus_unavailable_since or self._subscription_ready.is_set():
            return
        # Detach all identities first; only network closes are staggered.
        async with self._lock:
            users = list(self.connections)
            sockets = [ws for items in self.connections.values() for _, ws in items]
            self.connections.clear()
            leases = self._detach_socket_resources(sockets)
        async def finish():
            cleanup = asyncio.create_task(self._release_leases(leases))
            try:
                for offset in range(0, len(sockets), _BUS_CLOSE_BATCH_SIZE):
                    await self._close_detached(sockets[offset:offset + _BUS_CLOSE_BATCH_SIZE], 1013,
                                               "session registry unavailable", background=True)
                    if offset + _BUS_CLOSE_BATCH_SIZE < len(sockets):
                        await asyncio.sleep(random.uniform(0.02, 0.08))
                await asyncio.wait_for(cleanup, _SEND_TIMEOUT_SECONDS)
                await asyncio.gather(*(self._presence_remove(uid) for uid in users))
            except Exception:
                logger.warning("WebSocket outage cleanup failed", exc_info=True)

        # Once detached, recovery may cancel the grace watcher, but every old
        # transport still needs its close frame and resource cleanup.
        task = asyncio.create_task(finish())
        self._close_tasks.add(task)
        task.add_done_callback(self._close_tasks.discard)
        await asyncio.shield(task)

    async def _restore_bus(self) -> None:
        if self._bus_unavailable_since is not None:
            # Pub/sub has no replay. Check the primary before delivering again.
            await self._validate_socket_auth()
        if self._bus_failure_task is not None:
            self._bus_failure_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bus_failure_task
            self._bus_failure_task = None
        self._bus_unavailable_since = None
        # 在宣布订阅就绪前先注册 worker 路由键，避免首批连接落入未注册盲窗。
        client = redis_client.get_redis()
        if client is not None:
            with contextlib.suppress(Exception):
                now = time.time()
                async with client.pipeline(transaction=True) as pipe:
                    pipe.zadd(self._workers_key(), {self._worker_id: now})
                    pipe.zadd(self._routed_workers_key(), {self._worker_id: now})
                    pipe.expire(self._routed_workers_key(), _PRESENCE_TTL_SECONDS)
                    await pipe.execute()
        self._subscription_ready.set()

    # ── 跨进程（Redis）支持 ───────────────────────────────────────────

    def _channel(self) -> str:
        return redis_client.key("ws", "events")

    def _worker_channel(self, worker_id: str | None = None) -> str:
        return redis_client.key("ws", "worker", worker_id or self._worker_id)

    def _user_route_key(self, user_id: int) -> str:
        return redis_client.key("ws", "routes", user_id)

    def _presence_key(self, worker_id: str | None = None) -> str:
        return redis_client.key("ws", "online", worker_id or self._worker_id)

    def _workers_key(self) -> str:
        return redis_client.key("ws", "workers")

    def _routed_workers_key(self) -> str:
        return redis_client.key("ws", "routed-workers")

    async def start(self) -> None:
        """启动每 worker 批量安全核验；Redis 模式另启动订阅与在线心跳。"""
        if self._tasks:
            return
        self._tasks = [asyncio.create_task(self._auth_validation_loop())]
        if redis_client.get_redis() is not None:
            self._tasks.extend([
                asyncio.create_task(self._subscribe_loop()),
                asyncio.create_task(self._presence_loop()),
            ])

    async def _auth_validation_loop(self) -> None:
        """A lost publish cannot leave a healthy peer authorized indefinitely."""
        while True:
            # Retain the old safety cadence without a working revocation bus.
            interval = _AUTH_VALIDATION_INTERVAL_SECONDS
            if redis_client.get_redis() is None or not self._subscription_ready.is_set():
                interval = min(interval, 30.0)
            await asyncio.sleep(interval)
            try:
                await self._validate_socket_auth(periodic=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("WebSocket batch session validation failed", exc_info=True)
                await self._fail_closed_validation()

    async def _fail_closed_validation(self) -> None:
        self._auth_generation += 1
        async with self._lock:
            users = list(self.connections)
        for offset in range(0, len(users), _BUS_CLOSE_BATCH_SIZE):
            batch = users[offset:offset + _BUS_CLOSE_BATCH_SIZE]
            await asyncio.gather(
                *(
                    self._local_close_user(
                        uid, 1013, "session validation unavailable"
                    )
                    for uid in batch
                )
            )
            # 批间抖动，避免全部客户端同时重连。
            if offset + _BUS_CLOSE_BATCH_SIZE < len(users):
                await asyncio.sleep(random.uniform(0.02, 0.08))

    async def _invalid_socket_auth(self, snapshot, *, periodic: bool = False) -> list[tuple[WebSocket, SocketAuthSnapshot]]:
        # One bounded query per distinct-SID batch for the worker, never one
        # periodic User + UserSession pair for each socket or heartbeat.
        sids = list({auth.sid for _, auth in snapshot})
        rows = {}
        factory = db_session_module.async_session_factory
        if periodic and self._subscription_ready.is_set() and redis_client.get_redis() is not None:
            factory = db_session_module.read_session_factory or factory
        async with factory() as db:
            for offset in range(0, len(sids), _AUTH_VALIDATION_BATCH_SIZE):
                result = await db.execute(select(
                    UserSession.sid, UserSession.user_id, UserSession.expires_at, UserSession.revoked_at,
                    User.is_active, User.token_version, User.role,
                ).join(User, User.id == UserSession.user_id).where(
                    UserSession.sid.in_(sids[offset:offset + _AUTH_VALIDATION_BATCH_SIZE]),
                ))
                rows.update({row.sid: row for row in result})
        now = datetime.now(UTC).replace(tzinfo=None)
        invalid = []
        for ws, auth in snapshot:
            row = rows.get(auth.sid)
            if (row is None or row.user_id != auth.user_id or not row.is_active or row.revoked_at is not None
                or row.expires_at.replace(tzinfo=None) <= now or row.token_version != auth.token_version
                or getattr(row.role, "value", row.role) != auth.role):
                invalid.append((ws, auth))
        return invalid

    async def _validate_socket_auth(
        self, *, user_id: int | None = None, sid: str | None = None,
        code: int = 4001, reason: str = "session invalidated", fence: bool = False,
        periodic: bool = False,
    ) -> int:
        async with self._lock:
            # Also fence a database check in flight when no socket exists yet.
            if fence and user_id is not None:
                self._invalidate_auth(user_id)
            snapshot = [(ws, auth) for ws, auth in self._socket_auth.items()
                        if (user_id is None or auth.user_id == user_id) and (sid is None or auth.sid == sid)]
        if not snapshot:
            return 0
        # Only SQL/read validation has this deadline. A slow revoked client's
        # close must never turn a successful check into a worker-wide outage.
        check = self._invalid_socket_auth(snapshot, periodic=True) if periodic else self._invalid_socket_auth(snapshot)
        invalid = await asyncio.wait_for(check, _AUTH_VALIDATION_TIMEOUT_SECONDS)
        detached = []
        gone_users = []
        async with self._lock:
            targets: dict[int, set[WebSocket]] = {}
            for ws, auth in invalid:
                if self._socket_auth.get(ws) == auth:
                    targets.setdefault(auth.user_id, set()).add(ws)
            for uid, sockets in targets.items():
                if not fence:
                    self._invalidate_auth(uid)
                remaining = [item for item in self.connections.get(uid, ()) if item[1] not in sockets]
                if remaining:
                    self.connections[uid] = remaining
                else:
                    self.connections.pop(uid, None)
                    gone_users.append(uid)
                detached.extend(sockets)
            leases = self._detach_socket_resources(detached)
        await self._finish_detached(detached, leases, gone_users, code, reason, background=True)
        return len(detached)

    async def _local_invalidate_auth(
        self, user_id: int, code: int, reason: str, sid: str | None = None, *,
        fence: bool = True,
    ) -> int:
        try:
            return await self._validate_socket_auth(
                user_id=user_id,
                sid=sid,
                code=code,
                reason=reason,
                fence=fence,
            )
        except Exception:
            logger.warning(
                "WebSocket revocation validation failed", exc_info=True
            )
            # 单目标校验失败仅关闭该目标，不扩大为全 worker 断连。
            with contextlib.suppress(Exception):
                if sid is not None:
                    return await self._local_close_session(
                        user_id, sid, code, reason
                    )
                return await self._local_close_user(user_id, code, reason)
            return 0

    async def wait_revocation_bus(self) -> bool:
        if redis_client.get_redis() is None:
            return True
        await self.start()
        try:
            await asyncio.wait_for(self._subscription_ready.wait(), _SUBSCRIPTION_WAIT_SECONDS)
            return True
        except TimeoutError:
            return False

    async def stop(self) -> None:
        self._subscription_ready.clear()
        if self._bus_failure_task is not None:
            self._bus_failure_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bus_failure_task
            self._bus_failure_task = None
        self._bus_unavailable_since = None
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks = []
        for user_id in list(self.connections):
            await self.disconnect(user_id)
        while self._close_tasks:
            await asyncio.gather(*self._close_tasks, return_exceptions=True)
        client = redis_client.get_redis()
        if client is not None:
            with contextlib.suppress(Exception):
                await client.delete(self._presence_key())
                await client.zrem(self._workers_key(), self._worker_id)
                await client.zrem(self._routed_workers_key(), self._worker_id)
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
            if message.get("op") == "users":
                await self._publish_users(client, message)
            else:
                await client.publish(
                    self._channel(),
                    json.dumps({**message, "origin": self._worker_id}, ensure_ascii=False, default=str),
                )
            return True
        except Exception:
            logger.warning("WebSocket fanout publish failed", exc_info=True)
            await self._fail_closed_bus()
            if self._pubsub_client is not None:
                with contextlib.suppress(Exception):
                    await self._pubsub_client.aclose()
            return False

    async def _publish_users(self, client, message: dict) -> None:
        users = list(dict.fromkeys(message["user_ids"]))
        async with client.pipeline(transaction=False) as pipe:
            for uid in users:
                pipe.smembers(self._user_route_key(uid))
            cutoff = time.time() - _PRESENCE_TTL_SECONDS
            pipe.zrangebyscore(self._workers_key(), cutoff, "+inf")
            pipe.zrangebyscore(self._routed_workers_key(), cutoff, "+inf")
            results = await pipe.execute()
        routes, active_workers, routed_workers = (
            results[:-2], set(results[-2]), set(results[-1])
        )
        if active_workers - routed_workers:
            # During a rolling upgrade old peers only understand ws:events.
            # Use that channel once until every live peer supports routing.
            await client.publish(
                self._channel(),
                json.dumps(
                    {**message, "origin": self._worker_id},
                    ensure_ascii=False,
                    default=str,
                ),
            )
            return
        targets: dict[str, list[int]] = {}
        for uid, workers in zip(users, routes):
            workers = (set(workers) & active_workers) - {self._worker_id}
            # 离线或仅本 worker 在线时，不回落全局广播。
            if not workers:
                continue
            for worker in workers:
                targets.setdefault(self._worker_channel(worker), []).append(uid)
        if not targets:
            return
        async with client.pipeline(transaction=False) as pipe:
            for channel, user_ids in targets.items():
                pipe.publish(
                    channel,
                    json.dumps(
                        {
                            **message,
                            "user_ids": user_ids,
                            "origin": self._worker_id,
                        },
                        ensure_ascii=False,
                        default=str,
                    ),
                )
            await pipe.execute()

    async def _subscribe_loop(self) -> None:
        from redis.asyncio import Redis
        from redis.asyncio.retry import Retry
        from redis.backoff import NoBackoff

        backoff = 1.0
        while True:
            try:
                # 重连前关掉上一次的客户端，Redis 抖动期间不会泄漏连接。
                if self._pubsub_client is not None:
                    with contextlib.suppress(Exception):
                        await self._pubsub_client.aclose()
                # 独立订阅连接用显式 PING/PONG 验活；不允许驱动透明重连
                # 掩盖可能漏过撤销广播的间隙。恢复时先回主库复核身份。
                self._pubsub_client = Redis.from_url(
                    settings.REDIS_URL, decode_responses=True, health_check_interval=0,
                    socket_connect_timeout=3, socket_timeout=5, retry=Retry(NoBackoff(), 0),
                    client_name=f"ws-revocations-{self._worker_id}",
                )
                self._subscription_ready.clear()
                pubsub = self._pubsub_client.pubsub(ignore_subscribe_messages=False)
                await pubsub.subscribe(self._channel(), self._worker_channel())
                backoff = 1.0
                subscribed = set()
                next_ping = time.monotonic()
                pending_ping = None
                pong_deadline = 0.0
                while True:
                    now = time.monotonic()
                    if pending_ping is not None and now >= pong_deadline:
                        raise ConnectionError("WebSocket revocation subscriber heartbeat expired")
                    if pending_ping is None and now >= next_ping:
                        pending_ping = uuid.uuid4().hex
                        pong_deadline = now + _SUBSCRIPTION_PONG_TIMEOUT_SECONDS
                        await pubsub.ping(pending_ping)
                    message = await pubsub.get_message(timeout=1.0)
                    if message is None:
                        continue
                    if message.get("type") == "subscribe":
                        channel = message.get("channel")
                        if channel is not None:
                            subscribed.add(channel)
                        if channel is None or {self._channel(), self._worker_channel()} <= subscribed:
                            await self._restore_bus()
                        continue
                    if message.get("type") == "pong" and message.get("data") == pending_ping:
                        pending_ping = None
                        next_ping = time.monotonic() + _SUBSCRIPTION_HEARTBEAT_SECONDS
                        continue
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
            except Exception:
                logger.warning("WebSocket fanout subscriber error; retrying", exc_info=True)
                await self._fail_closed_bus()
                await asyncio.sleep(random.uniform(backoff / 2, backoff))
                backoff = min(backoff * 2, 5.0)

    async def _apply_remote(self, payload: dict) -> None:
        op = payload.get("op")
        try:
            if op in {"users", "broadcast"}:
                users = (
                    self.connections
                    if op == "broadcast"
                    else {int(uid) for uid in payload["user_ids"]}
                )
                for uid in users:
                    for _sid, ws in self.connections.get(uid, ()):
                        self._enqueue_delivery(uid, ws, payload["data"])
            elif op == "close_user":
                await self._local_close_user(
                    int(payload["user_id"]),
                    int(payload["code"]),
                    str(payload["reason"]),
                    background=True,
                )
            elif op in {"invalidate_user", "invalidate_session"}:
                uid = int(payload["user_id"])
                # 立即阻止旧授权入场，SQL 校验不阻塞订阅读取。
                self._invalidate_auth(uid)
                task = asyncio.create_task(
                    self._local_invalidate_auth(
                        uid,
                        int(payload["code"]),
                        str(payload["reason"]),
                        str(payload["sid"]) if op == "invalidate_session" else None,
                        fence=False,
                    )
                )
                self._close_tasks.add(task)
                task.add_done_callback(self._close_tasks.discard)
            elif op == "invalidate":
                _apply_cache_invalidation(str(payload.get("name") or ""))
            elif op == "close_session":
                await self._local_close_session(
                    int(payload["user_id"]),
                    str(payload["sid"]),
                    int(payload["code"]),
                    str(payload["reason"]),
                    background=True,
                )
        except Exception:
            logger.warning(
                "Failed to apply remote WebSocket op %s", op, exc_info=True
            )

    def _enqueue_delivery(self, uid: int, ws: WebSocket, data: dict) -> None:
        # 所有投递共用每 socket 的有界 FIFO，保持单写且隔离慢客户端。
        if ws in self._dropping:
            return
        pending = self._outboxes.setdefault(ws, deque())
        if len(pending) >= _REMOTE_QUEUE_LIMIT:
            self._dropping.add(ws)
            task = asyncio.create_task(
                self._drop_socket(uid, ws, 1013, "receiver too slow")
            )
            self._close_tasks.add(task)
            task.add_done_callback(self._close_tasks.discard)
            return
        pending.append(data)
        if ws not in self._writers:
            self._writers[ws] = asyncio.create_task(
                self._drain_remote(uid, ws, pending)
            )

    async def _drain_remote(self, uid: int, ws: WebSocket, pending: deque[dict]) -> None:
        try:
            while pending and ws not in self._dropping:
                if not await self._send_and_prune(uid, ws, pending.popleft()):
                    break
        finally:
            self._writers.pop(ws, None)
            self._outboxes.pop(ws, None)

    async def flush_deliveries(self) -> None:
        """等待当前所有异步投递队列排空（供测试确定性断言使用）。"""
        while self._writers:
            tasks = list(self._writers.values())
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _drop_socket(self, uid: int, ws: WebSocket, code: int, reason: str) -> None:
        try:
            async with self._lock:
                sockets = self.connections.get(uid, ())
                if not any(item[1] is ws for item in sockets):
                    return
                remaining = [item for item in sockets if item[1] is not ws]
                if remaining:
                    self.connections[uid] = remaining
                else:
                    self.connections.pop(uid, None)
                leases = self._detach_socket_resources([ws])
            await self._finish_detached([ws], leases, [] if remaining else [uid], code, reason, background=False)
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
            except Exception:
                logger.warning("WebSocket presence heartbeat failed", exc_info=True)
                await self._fail_closed_bus()
                if self._pubsub_client is not None:
                    with contextlib.suppress(Exception):
                        await self._pubsub_client.aclose()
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
            renewed = []
            for offset in range(0, len(leases), _PRESENCE_BATCH_SIZE):
                batch = leases[offset:offset + _PRESENCE_BATCH_SIZE]
                async with client.pipeline(transaction=False) as renewals:
                    for _ws, (uid, member, _) in batch:
                        renewals.eval(
                            _SOCKET_LEASE,
                            1,
                            redis_client.key("ws", "slots", uid),
                            member,
                            settings.WS_MAX_CONNECTIONS_PER_USER,
                            _PRESENCE_TTL_SECONDS,
                            "renew",
                        )
                    # 按批追加，结果顺序与 leases 一一对应。
                    renewed.extend(await renewals.execute())
            for (ws, lease), ok in zip(leases, renewed):
                if self._leases.get(ws) != lease:
                    continue
                uid, member, _ = lease
                if ok:
                    self._leases[ws] = (uid, member, deadline)
                else:
                    await self._drop_socket(uid, ws, 1013, "lease expired")
            async with self._lock:
                user_ids = [str(uid) for uid in self.connections]

        snapshot_uids = set(user_ids)
        key = self._presence_key()
        temporary_key = key + ":tmp"
        # 先清残留临时集；正式集直到 rename 才被原子替换。
        await client.delete(temporary_key)
        if user_ids:
            for offset in range(0, len(user_ids), _PRESENCE_BATCH_SIZE):
                batch = user_ids[offset:offset + _PRESENCE_BATCH_SIZE]
                async with client.pipeline(transaction=False) as pipe:
                    pipe.sadd(temporary_key, *batch)
                    pipe.expire(temporary_key, _PRESENCE_TTL_SECONDS)
                    await pipe.execute()
            await client.rename(temporary_key, key)
        else:
            # Redis 无空集合 key，不能对空集执行 rename。
            await client.delete(key)

        for offset in range(0, len(user_ids), _PRESENCE_BATCH_SIZE):
            batch = user_ids[offset:offset + _PRESENCE_BATCH_SIZE]
            async with client.pipeline(transaction=False) as pipe:
                for uid in batch:
                    pipe.sadd(self._user_route_key(uid), self._worker_id)
                    pipe.expire(
                        self._user_route_key(uid), _PRESENCE_TTL_SECONDS
                    )
                await pipe.execute()

        # 补偿 rename/delete 窗口内发生的并发连接与断开，避免丢失或复活。
        async with self._lock:
            current_uids = {str(uid) for uid in self.connections}
        added_uids = sorted(current_uids - snapshot_uids)
        removed_uids = sorted(snapshot_uids - current_uids)
        if added_uids or removed_uids:
            async with client.pipeline(transaction=False) as pipe:
                if added_uids:
                    pipe.sadd(key, *added_uids)
                    pipe.expire(key, _PRESENCE_TTL_SECONDS)
                    for uid in added_uids:
                        pipe.sadd(self._user_route_key(uid), self._worker_id)
                        pipe.expire(self._user_route_key(uid), _PRESENCE_TTL_SECONDS)
                if removed_uids:
                    pipe.srem(key, *removed_uids)
                    for uid in removed_uids:
                        pipe.srem(self._user_route_key(uid), self._worker_id)
                await pipe.execute()

        async with client.pipeline(transaction=True) as pipe:
            now = time.time()
            pipe.zremrangebyscore(
                self._workers_key(), "-inf", now - _PRESENCE_TTL_SECONDS
            )
            pipe.zadd(self._workers_key(), {self._worker_id: now})
            pipe.zremrangebyscore(
                self._routed_workers_key(), "-inf", now - _PRESENCE_TTL_SECONDS
            )
            pipe.zadd(self._routed_workers_key(), {self._worker_id: now})
            pipe.expire(self._routed_workers_key(), _PRESENCE_TTL_SECONDS)
            await pipe.execute()

    async def _presence_add(self, user_id: int) -> None:
        client = redis_client.get_redis()
        if client is None:
            return
        with contextlib.suppress(Exception):
            async with client.pipeline(transaction=False) as pipe:
                pipe.sadd(self._presence_key(), str(user_id))
                pipe.expire(self._presence_key(), _PRESENCE_TTL_SECONDS)
                pipe.sadd(self._user_route_key(user_id), self._worker_id)
                pipe.expire(self._user_route_key(user_id), _PRESENCE_TTL_SECONDS)
                await pipe.execute()

    async def _presence_remove(self, user_id: int) -> None:
        client = redis_client.get_redis()
        if client is None:
            return
        async with self._lock:
            if user_id in self.connections:
                return
        # 不持全局锁做 Redis I/O；若期间发生重连，立即补回在线与路由键。
        with contextlib.suppress(Exception):
            async with client.pipeline(transaction=False) as pipe:
                pipe.srem(self._presence_key(), str(user_id))
                pipe.srem(self._user_route_key(user_id), self._worker_id)
                await asyncio.wait_for(
                    pipe.execute(), _PRESENCE_REMOVE_TIMEOUT_SECONDS
                )
        async with self._lock:
            reconnected = user_id in self.connections
        if reconnected:
            await self._presence_add(user_id)

    async def connect(
        self, user_id: int, websocket: WebSocket, sid: str = "", *, auth_epoch: tuple[int, int] | None = None,
        token_version: int | None = None, role: str | None = None,
    ) -> bool:
        """注册一条用户连接。

        调用方须已完成 ``websocket.accept()``；对已接受的套接字二次
        accept 会触发 ASGI 协议错误（Expected ... got 'websocket.accept'）。

        ``sid`` 是设备会话 ID（``user_sessions.sid``），用于按设备精确关闭；
        默认空串只用于不关心设备维度的调用方（例如连接管理器的单元测试）。
        """
        limit = max(1, int(settings.WS_MAX_CONNECTIONS_PER_USER))
        client = redis_client.get_redis()
        if client is not None and auth_epoch is not None:
            try:
                await asyncio.wait_for(self._subscription_ready.wait(), _SUBSCRIPTION_WAIT_SECONDS)
            except TimeoutError:
                await websocket.close(code=1013, reason="session registry unavailable")
                return False
        if client is not None:
            member = uuid.uuid4().hex
            deadline = time.monotonic() + _PRESENCE_TTL_SECONDS
            try:
                admitted = await client.eval(_SOCKET_LEASE, 1, redis_client.key("ws", "slots", user_id),
                                             member, limit, _PRESENCE_TTL_SECONDS, "claim")
            except Exception:
                logger.warning("Cannot register distributed socket lease", exc_info=True)
                await self._fail_closed_bus()
                await websocket.close(code=1013, reason="connection registry unavailable")
                return False
            if not admitted:
                await websocket.close(code=4003, reason="too many connections")
                return False
            self._leases[websocket] = (user_id, member, deadline)
        evicted: list[WebSocket] = []
        invalid = True
        refusal_code, refusal_reason = 4001, "session invalidated"
        auth = (SocketAuthSnapshot(user_id, sid, token_version, getattr(role, "value", role))
                if token_version is not None and role is not None else None)
        for _ in range(3):
            async with self._lock:
                current_epoch = self.auth_epoch(user_id)
                failed_generation = auth_epoch is not None and (
                    auth_epoch[0] != current_epoch[0]
                    or auth_epoch[1] < self._forced_auth_epochs.get(user_id, 0)
                    or (client is not None and not self._subscription_ready.is_set())
                )
                refresh_identity = auth_epoch is not None and auth_epoch != current_epoch
                if failed_generation or (refresh_identity and auth is None):
                    break
                if not refresh_identity:
                    sockets = self.connections.setdefault(user_id, [])
                    first = not sockets
                    sockets.append((sid, websocket))
                    if auth is not None:
                        self._socket_auth[websocket] = auth
                    # 单用户连接数上限：超出时关闭最早的连接。
                    while client is None and len(sockets) > limit:
                        evicted.append(sockets.pop(0)[1])
                    invalid = False
                    break
            # A delayed business event also fences valid new handshakes. Re-read
            # their own identity instead of rejecting them with an old version.
            try:
                stale = await asyncio.wait_for(self._invalid_socket_auth([(websocket, auth)]),
                                               _AUTH_VALIDATION_TIMEOUT_SECONDS)
            except Exception:
                logger.warning("WebSocket admission revalidation failed", exc_info=True)
                refusal_code, refusal_reason = 1013, "authentication unavailable"
                break
            if stale:
                break
            auth_epoch = current_epoch
        if invalid:
            await self._release_sockets([websocket])
            await websocket.close(code=refusal_code, reason=refusal_reason)
            return False
        for old in evicted:
            await self._release_sockets([old])
            with contextlib.suppress(Exception):
                await old.close(code=4003, reason="too many connections")
        if first:
            await self._presence_add(user_id)
        return True

    async def _release_sockets(self, sockets: list[WebSocket]) -> None:
        await self._release_leases(self._detach_socket_resources(sockets))

    def _detach_socket_resources(self, sockets: list[WebSocket]) -> list[tuple[int, str, float]]:
        # Detach before awaiting Redis, so a removed socket cannot resume delivery.
        leases = []
        for ws in sockets:
            self._socket_auth.pop(ws, None)
            writer = self._writers.pop(ws, None)
            if writer and writer is not asyncio.current_task():
                writer.cancel()
            self._outboxes.pop(ws, None)
            lease = self._leases.pop(ws, None)
            if lease:
                leases.append(lease)
        return leases

    async def _release_leases(self, leases: list[tuple[int, str, float]]) -> None:
        if leases:
            client = redis_client.get_redis()
            if client is not None:
                with contextlib.suppress(Exception):
                    async def release():
                        async with client.pipeline(transaction=False) as pipe:
                            for uid, member, _ in leases:
                                pipe.zrem(redis_client.key("ws", "slots", uid), member)
                            await pipe.execute()
                    await asyncio.wait_for(release(), _SEND_TIMEOUT_SECONDS)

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
        if self._bus_unavailable_since is not None and websocket in self._socket_auth:
            # Keep the transport through a transient outage, but do not deliver
            # business data until missed revocations have been checked.
            return False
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
        """强制关闭所有 worker 连接；数据库业务撤销请用 invalidate_user_connections。"""
        _, closed = await asyncio.gather(
            self._publish({"op": "close_user", "user_id": user_id, "code": code, "reason": reason}),
            self._local_close_user(user_id, code, reason),
        )
        return closed

    async def invalidate_user_connections(
        self, user_id: int, code: int = 4001, reason: str = "session invalidated",
    ) -> int:
        """按已提交的数据库身份撤销；延迟事件保留后来验证有效的登录。"""
        _, closed = await asyncio.gather(
            self._publish({"op": "invalidate_user", "user_id": user_id, "code": code, "reason": reason}),
            self._local_invalidate_auth(user_id, code, reason),
        )
        return closed

    async def invalidate_session(
        self, user_id: int, sid: str, code: int = 4002, reason: str = "device limit",
    ) -> int:
        """核验指定 SID 的已提交撤销状态，不关闭后来建立的有效身份。"""
        _, closed = await asyncio.gather(
            self._publish({"op": "invalidate_session", "user_id": user_id, "sid": sid, "code": code, "reason": reason}),
            self._local_invalidate_auth(user_id, code, reason, sid),
        )
        return closed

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
            self._invalidate_auth(user_id)
            self._forced_auth_epochs[user_id] = self.auth_epoch(user_id)[1]
            sockets = [ws for _sid, ws in self.connections.pop(user_id, ())]
            leases = self._detach_socket_resources(sockets)
        if not sockets:
            return 0
        return await self._finish_detached(sockets, leases, [user_id], code, reason, background)

    async def _finish_detached(self, sockets, leases, gone_users, code, reason, background):
        if not sockets:
            return 0

        async def cleanup():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.gather(
                    self._release_leases(leases), *(self._presence_remove(uid) for uid in gone_users),
                ), _SEND_TIMEOUT_SECONDS)

        async def finish():
            _, closed = await asyncio.gather(cleanup(), self._close_detached(sockets, code, reason, False))
            return closed

        if background:
            task = asyncio.create_task(finish())
            self._close_tasks.add(task)
            task.add_done_callback(self._close_tasks.discard)
            return len(sockets)
        return await finish()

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
        _, closed = await asyncio.gather(
            self._publish({"op": "close_session", "user_id": user_id, "sid": sid, "code": code, "reason": reason}),
            self._local_close_session(user_id, sid, code, reason),
        )
        return closed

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
            self._invalidate_auth(user_id)
            self._forced_auth_epochs[user_id] = self.auth_epoch(user_id)[1]
            sockets = self.connections.get(user_id) or []
            targets = [ws for item_sid, ws in sockets if item_sid == sid]
            if targets:
                remaining = [item for item in sockets if item[0] != sid]
                if remaining:
                    self.connections[user_id] = remaining
                else:
                    self.connections.pop(user_id, None)
                    gone = True
            leases = self._detach_socket_resources(targets)
        if not targets:
            return 0
        return await self._finish_detached(targets, leases, [user_id] if gone else [], code, reason, background)

    async def send_to_user(self, user_id: int, data: dict) -> None:
        """向用户的全部在线连接（所有 worker）并发发送。"""
        await self.send_to_users([user_id], data)

    async def send_to_users(self, user_ids: list[int], data: dict) -> None:
        """同一份数据按在线 worker 路由，避免所有节点反序列化私聊。"""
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
        # 本地与远程投递共用单写队列，不等待客户端网络 I/O。
        for uid, ws in socket_pairs:
            self._enqueue_delivery(uid, ws, data)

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
        except Exception:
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
        for user_id, websocket in socket_pairs:
            self._enqueue_delivery(user_id, websocket, data)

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
