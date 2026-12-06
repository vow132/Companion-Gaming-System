"""多 worker 共享状态（Redis）路径测试。

本地/CI 没有可达的 Redis 时整文件跳过；设置环境变量 ``TEST_REDIS_URL``
（默认 redis://127.0.0.1:6379/15）即可运行。覆盖：验证码一次性消费与绑定、
两种限流、活跃用户登记表、WebSocket 跨进程扇出 / 在线集合 / 跨进程踢线，
以及定时任务的 MySQL 全局锁。
"""

import asyncio
import os
import uuid

import pytest

from app.core import redis_client
from app.core.config import settings

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/15")


async def _redis_available() -> bool:
    from redis.asyncio import Redis

    client = Redis.from_url(TEST_REDIS_URL, socket_connect_timeout=1)
    try:
        await client.ping()
        return True
    except Exception:
        return False
    finally:
        await client.aclose()


@pytest.fixture
async def shared_redis(monkeypatch):
    if not await _redis_available():
        pytest.skip("Redis not reachable")
    monkeypatch.setattr(settings, "REDIS_URL", TEST_REDIS_URL)
    monkeypatch.setattr(settings, "REDIS_KEY_PREFIX", f"test-{uuid.uuid4().hex[:8]}:")
    redis_client.set_redis_for_tests(None)
    client = redis_client.get_redis()
    yield client
    await redis_client.close_redis()


async def test_captcha_is_one_time_and_scene_bound(shared_redis):
    from app.services import captcha_service

    captcha_id, png = await captcha_service.acreate("register")
    assert png.startswith(b"\x89PNG")
    code = (await shared_redis.hgetall(redis_client.key("captcha", captcha_id)))["code"]

    # 场景不符：消费掉且失败
    assert not await captcha_service.averify(captcha_id, code, "accept")
    assert not await captcha_service.averify(captcha_id, code, "register")

    captcha_id, _ = await captcha_service.acreate("register")
    code = (await shared_redis.hgetall(redis_client.key("captcha", captcha_id)))["code"]
    assert await captcha_service.averify(captcha_id, code.upper(), "register")
    # 一次性
    assert not await captcha_service.averify(captcha_id, code, "register")


async def test_accept_captcha_binding_and_replacement(shared_redis):
    from app.services import captcha_service

    first, _ = await captcha_service.acreate("accept", subject=7, user_id=3)
    first_code = (await shared_redis.hgetall(redis_client.key("captcha", first)))["code"]
    second, _ = await captcha_service.acreate("accept", subject=7, user_id=3)
    second_code = (await shared_redis.hgetall(redis_client.key("captcha", second)))["code"]

    # 重新取码作废上一张
    assert not await captcha_service.averify(first, first_code, "accept", subject=7, user_id=3)
    # 跨账号不可用（且被消费）
    assert not await captcha_service.averify(second, second_code, "accept", subject=7, user_id=4)

    third, _ = await captcha_service.acreate("accept", subject=7, user_id=3)
    third_code = (await shared_redis.hgetall(redis_client.key("captcha", third)))["code"]
    assert await captcha_service.averify(third, third_code, "accept", subject=7, user_id=3)


async def test_captcha_fixed_window_rate_limit(shared_redis):
    from app.services import captcha_service

    results = [await captcha_service.acheck_rate_limit("scene:ip:1.2.3.4", 3) for _ in range(5)]
    assert results == [True, True, True, False, False]


async def test_sliding_window_rate_limit_shared(shared_redis):
    from app.services import rate_limit_service

    assert await rate_limit_service.acheck("unit:redis", 2, 60) == (True, 0)
    assert await rate_limit_service.acheck("unit:redis", 2, 60) == (True, 0)
    allowed, retry_after = await rate_limit_service.acheck("unit:redis", 2, 60)
    assert allowed is False
    assert 1 <= retry_after <= 60


async def test_active_user_registry_shared(shared_redis):
    from app.services import active_user_registry

    await active_user_registry.touch(11)
    await active_user_registry.touch(22)
    assert await active_user_registry.recent_user_ids(120) == {11, 22}


class _FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


async def _wait_for(predicate, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)


async def test_websocket_fanout_across_workers(shared_redis):
    from app.services.connection_manager import ConnectionManager

    worker_a = ConnectionManager()
    worker_b = ConnectionManager()
    await worker_a.start()
    await worker_b.start()
    try:
        await asyncio.sleep(0.3)  # 等两个订阅就绪
        socket = _FakeSocket()
        await worker_b.connect(42, socket, "sid-1")

        # A 进程上的在线集合能看到 B 进程的用户
        await worker_b._refresh_presence()
        assert 42 in await worker_a.online_user_ids()

        await worker_a.send_to_user(42, {"event": "ping-from-a"})
        await _wait_for(lambda: socket.sent)
        assert socket.sent[0] == {"event": "ping-from-a"}

        await worker_a.close_user_connections(42, code=4001, reason="password changed")
        await _wait_for(lambda: socket.closed is not None)
        assert socket.closed == (4001, "password changed")
        assert 42 not in worker_b.connections
    finally:
        await worker_a.stop()
        await worker_b.stop()


async def test_socket_slots_are_global_and_released(shared_redis, monkeypatch):
    from app.services.connection_manager import ConnectionManager

    a, b = ConnectionManager(), ConnectionManager()
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_USER", 2)
    sockets = [_FakeSocket() for _ in range(3)]
    try:
        assert all(await asyncio.gather(a.connect(42, sockets[0]), b.connect(42, sockets[1])))
        assert not await b.connect(42, sockets[2])
        assert sockets[2].closed[0] == 4003
        await a.disconnect(42, sockets[0])
        replacement = _FakeSocket()
        assert await b.connect(42, replacement)
        await shared_redis.zadd(b._workers_key(), {"dead-worker": 0})
        await b._refresh_presence()
        assert await shared_redis.zscore(b._workers_key(), "dead-worker") is None
        assert await shared_redis.zcard(redis_client.key("ws", "slots", 42)) == 2
        await b.close_user_connections(42)
        assert await shared_redis.zcard(redis_client.key("ws", "slots", 42)) == 0
    finally:
        await asyncio.gather(a.stop(), b.stop())


async def test_slow_remote_reader_does_not_block_other_users(shared_redis):
    from app.services.connection_manager import ConnectionManager

    a, b = ConnectionManager(), ConnectionManager()
    slow, fast = _FakeSocket(), _FakeSocket()
    started, release = asyncio.Event(), asyncio.Event()

    async def blocked_send(data):
        started.set()
        await release.wait()
        slow.sent.append(data)

    slow.send_json = blocked_send
    await asyncio.gather(a.start(), b.start())
    try:
        await asyncio.sleep(0.3)
        assert await b.connect(42, slow)
        assert await b.connect(43, fast)
        await a.send_to_user(42, {"event": "slow"})
        await asyncio.wait_for(started.wait(), 2.0)
        await a.send_to_user(43, {"event": "next"})
        await _wait_for(lambda: fast.sent, timeout=2.0)
        assert not slow.sent
        release.set()
        await _wait_for(lambda: slow.sent)
    finally:
        release.set()
        await asyncio.gather(a.stop(), b.stop())


async def test_cache_invalidation_reaches_other_workers(shared_redis):
    from app.services import site_setting_service
    from app.services.connection_manager import ConnectionManager

    worker_a = ConnectionManager()
    worker_b = ConnectionManager()
    await worker_a.start()
    await worker_b.start()
    try:
        await asyncio.sleep(0.3)
        site_setting_service._HALL_SORT_CACHE["expires_at"] = 10**12
        await worker_a.publish_cache_invalidation("hall_sort")
        await _wait_for(lambda: site_setting_service._HALL_SORT_CACHE["expires_at"] == 0.0)
    finally:
        await worker_a.stop()
        await worker_b.stop()


async def test_in_memory_connection_cap_evicts_oldest_socket(monkeypatch):
    from app.services.connection_manager import ConnectionManager

    # Exercise standalone policy even when the suite configures shared Redis.
    monkeypatch.setattr(redis_client, "get_redis", lambda: None)
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_USER", 2)
    manager = ConnectionManager()
    sockets = [_FakeSocket() for _ in range(3)]
    for index, socket in enumerate(sockets):
        await manager.connect(5, socket, f"sid-{index}")
    assert sockets[0].closed is not None
    assert [ws for _sid, ws in manager.connections[5]] == sockets[1:]


async def test_singleton_lock_runs_job_once():
    from app.core.singleton import run_exclusive

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_job() -> str:
        started.set()
        await release.wait()
        return "done"

    first = asyncio.create_task(run_exclusive("unit-test-lock", slow_job))
    await asyncio.wait_for(started.wait(), timeout=5)
    ran, result = await run_exclusive("unit-test-lock", slow_job)
    assert (ran, result) == (False, None)
    release.set()
    assert await first == (True, "done")
    # 释放后可再次获取
    release.set()
    assert await run_exclusive("unit-test-lock", slow_job) == (True, "done")
