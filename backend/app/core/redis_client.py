"""可选的 Redis 共享状态客户端。

未配置 ``REDIS_URL`` 时 ``get_redis()`` 返回 None，调用方回退到进程内实现
（单 worker 单副本部署的历史行为，测试默认也走这条路径）。配置后验证码、
限流、在线用户登记表、WebSocket 跨进程扇出全部走 Redis，多 worker / 多副本
之间才能共享状态。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.core.config import settings

if TYPE_CHECKING:  # pragma: no cover
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

_client: "Redis | None" = None


def redis_enabled() -> bool:
    return bool((settings.REDIS_URL or "").strip())


def key(*parts: object) -> str:
    """统一加前缀，便于同一 Redis 上多环境共存。"""
    return settings.REDIS_KEY_PREFIX + ":".join(str(p) for p in parts)


def get_redis() -> "Redis | None":
    """返回进程级共享的 Redis 客户端；未配置时返回 None。"""
    global _client
    if not redis_enabled():
        return None
    if _client is None:
        from redis.asyncio import Redis

        _client = Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=5,
            health_check_interval=30,
        )
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        try:
            await _client.aclose()
        except Exception:  # noqa: BLE001
            logger.warning("Redis client close failed", exc_info=True)
        _client = None


def set_redis_for_tests(client: "Redis | None") -> None:
    """测试钩子：注入（或清除）客户端。"""
    global _client
    _client = client
